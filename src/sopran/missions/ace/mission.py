"""ACE Level 2 magnetometer and solar wind plasma measurements at L1."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.availability import (
    Availability,
    MissingMode,
    MissingUnit,
    validate_missing_mode,
)
from sopran.core.cdf import cdf_epoch, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.spdf import (
    daily_cdf_paths,
    daily_cdf_plan,
    daily_cdf_relative,
    select_cdf_interval,
)
from sopran.core.store import Store
from sopran.core.time import TimeRange, day

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/ace/"
_DOCS = public_doc_urls("data/ace/")
_LANGUAGES = ("ja", "en")
_MAG = "mag/level_2_cdaweb/mfi_h0"
_SWEPAM = "swepam/level_2_cdaweb/swe_h0"
#: First day of each dataset in the SPDF archive (first file of the first year directory).
_COVERAGE_START = {"ac_h0_mfi": "1997-09-02", "ac_h0_swe": "1998-02-04"}


def _variable(
    name: str,
    dims: tuple[str, ...],
    units: str,
    description: str,
    *,
    integration_seconds: float,
    frame: str | None = None,
    quality: str | None = None,
) -> VariableSchema:
    # Time fields follow the CDAWeb master CDFs (ac_h0_mfi/ac_h0_swe_00000000_v01.cdf):
    # Epoch is "Time, beginning of interval"; Time_resolution is 16 s (MFI), 64 s (SWE).
    return VariableSchema(
        name,
        dims,
        units,
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference="interval_start",
        integration_seconds=integration_seconds,
        quality=quality,
    )


_XYZ = ("time", "component")
_FIELD = _variable(
    "magnetic_field",
    _XYZ,
    "nT",
    "MAG 16-second mean magnetic field vector.",
    integration_seconds=16.0,
    frame="GSE",
    quality="data_quality",
)
_MAGNITUDE = _variable(
    "magnetic_field_magnitude",
    ("time",),
    "nT",
    "Provider's mean field magnitude.",
    integration_seconds=16.0,
    quality="data_quality",
)
_DENSITY = _variable(
    "proton_density", ("time",), "cm^-3", "SWEPAM proton number density.", integration_seconds=64.0
)
_SPEED = _variable(
    "proton_speed", ("time",), "km/s", "SWEPAM solar wind bulk speed.", integration_seconds=64.0
)
_VELOCITY = _variable(
    "velocity", _XYZ, "km/s", "SWEPAM solar wind velocity.", integration_seconds=64.0, frame="GSE"
)
_TEMPERATURE = _variable(
    "radial_proton_temperature",
    ("time",),
    "K",
    "SWEPAM radial component of the proton temperature.",
    integration_seconds=64.0,
)
_POSITION = _variable(
    "spacecraft_position",
    _XYZ,
    "km",
    "ACE position relative to Earth's center at the SWEPAM observation time.",
    integration_seconds=64.0,
    frame="GSE",
)
ACE_MAG_SCHEMA = InstrumentSchema("ace", "mag", (_FIELD, _MAGNITUDE))
ACE_SWEPAM_SCHEMA = InstrumentSchema(
    "ace", "swepam", (_DENSITY, _VELOCITY, _SPEED, _TEMPERATURE, _POSITION)
)

_GUIDE = {
    "ja": """# ACE MAG・SWEPAM

ACEは太陽・地球系のL1付近で太陽風を観測します。SOPRANはNASA SPDFのLevel 2日別CDF
（`AC_H0_MFI`、`AC_H0_SWE`）を、衛星での観測時刻のまま読みます。

- `mag.magnetic_field`、`mag.magnetic_field_magnitude`：16秒平均の磁場（nT、GSE）。
  `data_quality`座標は配布元の`Q_FLAG`（0が良好）。
- `swepam.proton_density`、`velocity`、`proton_speed`、`radial_proton_temperature`、
  `spacecraft_position`：64秒の陽子モーメントと地球中心GSEの衛星位置。

時刻は各平均区間の開始（UTC）です。`plan()`で読むファイルとStoreでの状態を確認でき、
`load(missing="warn")`で無い日とその理由（未取得・配布元に無い・観測期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# ACE MAG and SWEPAM

ACE observes the solar wind near the Sun-Earth L1 point. SOPRAN reads the daily Level 2
CDF files of NASA SPDF (`AC_H0_MFI`, `AC_H0_SWE`) at the spacecraft observation times.

- `mag.magnetic_field`, `mag.magnetic_field_magnitude`: 16-second mean field (nT, GSE).
  The `data_quality` coordinate is the provider's `Q_FLAG` (0 is good).
- `swepam.proton_density`, `velocity`, `proton_speed`, `radial_proton_temperature`,
  `spacecraft_position`: 64-second proton moments and the Earth-centered GSE position.

Times mark the start of each averaging interval (UTC). `plan()` lists the files a load reads
and their state in the Store; `load(missing="warn")` reports days without data and why (not
downloaded, not in the archive, outside the coverage, no records).

See the public documentation for details: {url}
""",
}


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"ACE guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.ace",
        url=_DOCS[language],
        urls=_DOCS,
        language=language,
        available_languages=_LANGUAGES,
        translations={lang: text for lang, text in pages.items() if lang != language},
    )


def _example_page(title: str, code: str) -> GuidePage:
    return GuidePage(
        title=title,
        markdown=f"# {title}\n\n```python\n{code.strip()}\n```\n",
        source="sopran.missions.ace.examples",
    )


@dataclass(frozen=True)
class AceVariable:
    """One ACE variable read from the daily SPDF CDF files."""

    mission: Ace
    instrument: str
    definition: VariableSchema
    cdf_name: str
    directory: str
    dataset: str

    @property
    def name(self) -> str:
        return self.definition.name

    @property
    def dataset_id(self) -> str:
        return f"ace.{self.instrument}.{self.name}"

    def schema(self) -> VariableSchema:
        return self.definition

    def info(self) -> InfoPage:
        schema = self.definition
        return InfoPage(
            title=self.dataset_id,
            lines=(
                f"description: {schema.description}",
                f"dims: {', '.join(schema.dims)}",
                f"units: {schema.units}",
                f"frame: {schema.frame or 'none'}",
                f"time: {schema.time_label()}",
                f"quality: {schema.quality or 'none'}",
                f"source: NASA SPDF {self.dataset.upper()} variable {self.cdf_name}",
                f"coverage: from {_COVERAGE_START[self.dataset]}",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return (self.mission.mag if self.instrument == "mag" else self.mission.swepam).guide(
            language=language
        )

    def example(self) -> GuidePage:
        return _example_page(
            f"ACE {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T06:00"))
endpoint = view.ace.{self.instrument}.{self.name}
print(endpoint.plan())          # files, Store status, provider URLs
data = endpoint.load(missing="warn")
data.missing                    # days without data and why
data.plot()
""",
        )

    def plan(
        self, time: TimeRange | None = None, *, download: DownloadMode | None = None
    ) -> LoadPlan:
        """Daily files a ``load()`` over ``time`` reads and where they are now (no network)."""

        selected = self.mission._selected(time, self.dataset_id)
        inside, outside = _coverage(selected, self.dataset)
        planned = [
            _unavailable(self.mission.files, self.directory, self.dataset, unit) for unit in outside
        ]
        if inside is not None:
            planned.extend(daily_cdf_plan(self.mission.files, self.directory, self.dataset, inside))
        years = sorted({label[:4] for label in (inside.days() if inside is not None else ())})
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"provider_dataset": self.dataset.upper(), "variable": self.cdf_name},
            download=self.mission._policy(download),
            remote_directories=tuple(f"{_BASE}{self.directory}/{year}/" for year in years),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Load the native UTC interval-start records in the half-open selection.

        Days without data are listed in ``result.availability`` with a reason;
        ``missing="warn"`` warns and ``missing="error"`` raises for them.
        """

        validate_missing_mode(missing)
        selected = self.mission._selected(time, self.dataset_id)
        policy = self.mission._policy(download)
        arrays, paths, units = _read_days(
            self.mission.files,
            self.directory,
            self.dataset,
            selected,
            policy,
            self._array,
        )
        data = select_cdf_interval(arrays, selected) if arrays else self._array(None)
        data.name = self.definition.name
        data.attrs.update(
            units=self.definition.units,
            dataset_id=self.dataset.upper(),
            source_variable=self.cdf_name,
            time_scale="UTC",
            time_reference="interval_start",
        )
        if self.definition.frame:
            data.attrs["frame"] = self.definition.frame
        availability = Availability(selected, units)
        availability.report(missing, label=f"{self.dataset_id} ({self.dataset.upper()})")
        return SopranArray(
            self.definition.name,
            selected,
            self.definition,
            tuple(paths),
            xr=data,
            availability=availability,
        )

    def _array(self, path: Path | None) -> xr.DataArray:
        import xarray as xr

        vector = "component" in self.definition.dims
        times = np.empty(0, dtype="datetime64[ns]")
        values = np.empty((0, 3) if vector else (0,))
        quality = np.empty(0)
        if path is not None:
            cdf = open_cdf(path, extra="ace")
            epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
            if not isinstance(epoch, str):
                raise DecodeError(f"Missing epoch dependency for {self.cdf_name} in {path}")
            times = cdf_epoch(cdf, epoch)
            values = cdf_values(cdf, self.cdf_name, rows=times.size)
            if values.shape != ((times.size, 3) if vector else (times.size,)):
                raise DecodeError(f"Unexpected shape {values.shape} for {self.cdf_name} in {path}")
            if self.dataset == "ac_h0_mfi":
                quality = cdf_values(cdf, "Q_FLAG", rows=times.size)
        data = xr.DataArray(values, dims=self.definition.dims, coords={"time": times})
        if vector:
            data = data.assign_coords(component=["x", "y", "z"])
        if self.dataset == "ac_h0_mfi":
            data = data.assign_coords(data_quality=("time", quality, {"source_variable": "Q_FLAG"}))
        return data


class _AceInstrument:
    name: str
    schema_definition: InstrumentSchema
    title: str

    def __init__(self, mission: Ace) -> None:
        self.mission = mission

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"ACE.{self.name.upper()}",
            lines=tuple(
                f"{variable.name}: {variable.description}"
                for variable in self.schema_definition.variables
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page(self.title, language).with_schema(self.schema_definition)

    def example(self) -> GuidePage:
        first = self.schema_definition.variables[0].name
        return _example_page(
            f"ACE {self.name.upper()} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T06:00"))
data = view.ace.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, AceVariable]:
        return {
            variable.name: getattr(self, variable.name)
            for variable in self.schema_definition.variables
        }


class AceMag(_AceInstrument):
    name = "mag"
    schema_definition = ACE_MAG_SCHEMA
    title = "ACE MAG"

    def __init__(self, mission: Ace) -> None:
        super().__init__(mission)
        self.magnetic_field = AceVariable(mission, "mag", _FIELD, "BGSEc", _MAG, "ac_h0_mfi")
        self.magnetic_field_magnitude = AceVariable(
            mission, "mag", _MAGNITUDE, "Magnitude", _MAG, "ac_h0_mfi"
        )


class AceSwepam(_AceInstrument):
    name = "swepam"
    schema_definition = ACE_SWEPAM_SCHEMA
    title = "ACE SWEPAM"

    def __init__(self, mission: Ace) -> None:
        super().__init__(mission)
        self.proton_density = AceVariable(mission, "swepam", _DENSITY, "Np", _SWEPAM, "ac_h0_swe")
        self.velocity = AceVariable(mission, "swepam", _VELOCITY, "V_GSE", _SWEPAM, "ac_h0_swe")
        self.proton_speed = AceVariable(mission, "swepam", _SPEED, "Vp", _SWEPAM, "ac_h0_swe")
        self.spacecraft_position = AceVariable(
            mission, "swepam", _POSITION, "SC_pos_GSE", _SWEPAM, "ac_h0_swe"
        )
        self.radial_proton_temperature = AceVariable(
            mission, "swepam", _TEMPERATURE, "Tpr", _SWEPAM, "ac_h0_swe"
        )


class Ace:
    """ACE Level 2 MAG field and SWEPAM plasma at spacecraft observation times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "ace", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.mag = AceMag(self)
        self.swepam = AceSwepam(self)

    @classmethod
    def from_view(cls, view: View) -> Ace:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def info(self) -> InfoPage:
        return InfoPage(
            title="ACE",
            lines=(
                "mag: MAG 16-second magnetic field (AC_H0_MFI)",
                "swepam: SWEPAM 64-second proton moments and position (AC_H0_SWE)",
                "source: NASA SPDF daily Level 2 CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("ACE", language)

    def example(self) -> GuidePage:
        return _example_page(
            "ACE Example",
            """
import sopran as spn

view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T00:15"))
field = view.ace.mag.magnetic_field.load()
density = view.ace.swepam.proton_density.load()
field.where(field.to_xarray().data_quality == 0).plot()
""",
        )

    def endpoints(self) -> dict[str, AceVariable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in (self.mag, self.swepam)
            for name, endpoint in instrument.variables().items()
        }

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2008-02-01", "2008-02-02")), '
                "or use spn.view(time=...).ace"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


def _coverage(
    selected: TimeRange, dataset: str
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the dataset's coverage and the days before it."""

    first = _COVERAGE_START[dataset]
    start = day(first).start
    outside = tuple(
        MissingUnit(
            day(label),
            "outside_coverage",
            detail=f"{dataset.upper()} starts {first}",
        )
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


def _unavailable(
    files: ArchiveFiles, directory: str, dataset: str, unit: MissingUnit
) -> PlannedFile:
    assert unit.time is not None
    folder, _stem, display = daily_cdf_relative(
        directory, dataset, unit.time.start.date().isoformat()
    )
    relative = f"{folder}/{display}"
    return PlannedFile(
        provider_path=relative,
        status="unavailable",
        raw_path=files.raw_relative(relative),
        time=unit.time,
        note=unit.detail,
    )


_DAY_IN_NAME = re.compile(r"_(\d{4})(\d{2})(\d{2})_v\d+\.cdf$")


def _read_days(
    files: ArchiveFiles,
    directory: str,
    dataset: str,
    selected: TimeRange,
    policy: DownloadMode,
    read: Callable[[Path], xr.DataArray],
) -> tuple[list[xr.DataArray], list[Path], tuple[MissingUnit, ...]]:
    """Read every daily file of ``selected`` and the missing days with reasons."""

    inside, outside = _coverage(selected, dataset)
    units = list(outside)
    arrays: list[xr.DataArray] = []
    paths: list[Path] = []
    if inside is not None:
        found, absent = daily_cdf_paths(files, directory, dataset, inside, policy)
        units.extend(absent)
        for path in found:
            array = read(path)
            arrays.append(array)
            paths.append(path)
            unit = _no_records(array, path, inside, directory)
            if unit is not None:
                units.append(unit)
    units.sort(key=lambda unit: unit.time.start if unit.time is not None else selected.start)
    return arrays, paths, tuple(units)


def _no_records(
    array: xr.DataArray, path: Path, inside: TimeRange, directory: str
) -> MissingUnit | None:
    match = _DAY_IN_NAME.search(path.name)
    if match is None:
        return None
    label = "-".join(match.groups())
    window = day(label)
    start = max(window.start, inside.start)
    stop = min(window.stop, inside.stop)
    times = array["time"].values
    lower = np.datetime64(start.replace(tzinfo=None), "ns")
    upper = np.datetime64(stop.replace(tzinfo=None), "ns")
    if np.any((times >= lower) & (times < upper)):
        return None
    return MissingUnit(
        TimeRange(start, stop),
        "no_records",
        f"{directory}/{label[:4]}/{path.name}",
    )


__all__ = ["ACE_MAG_SCHEMA", "ACE_SWEPAM_SCHEMA", "Ace", "AceMag", "AceSwepam", "AceVariable"]
