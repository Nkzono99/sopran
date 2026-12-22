"""MMS FGM magnetic field and FPI fast-survey ion and electron moments from NASA SPDF."""

from __future__ import annotations

import re
from collections.abc import MutableMapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import numpy as np

from sopran.core.archive import ArchiveFiles, list_archive_files
from sopran.core.availability import (
    Availability,
    MissingMode,
    MissingReason,
    MissingUnit,
    validate_missing_mode,
)
from sopran.core.cdf import cdf_epoch, cdf_raw, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.positions import Positions
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.spdf import select_cdf_interval
from sopran.core.store import Store
from sopran.core.time import TimeRange, day

if TYPE_CHECKING:
    import xarray as xr
    from cdflib import CDF

    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/mms/"
_DOCS = public_doc_urls("data/mms/")
_LANGUAGES = ("ja", "en")
_XYZ = ("time", "component")
_SPECTRUM = ("time", "energy_bin")
PROBES = ("mms1", "mms2", "mms3", "mms4")
_VERSION = r"_v(\d+)\.(\d+)\.(\d+)\.cdf"


@dataclass(frozen=True)
class _Product:
    """One MMS L2 data product: its SPDF folder and how its files split a day."""

    key: str
    dataset: str
    directory: str
    stem: str
    #: FPI fast survey splits a day into files named by their start time
    #: (``..._<YYYYMMDD><hhmmss>_v<X.Y.Z>.cdf``); FGM survey has one file per day.
    segmented: bool

    def dataset_id(self, probe: str) -> str:
        return f"{probe}_{self.dataset}".upper()

    def folder(self, probe: str, label: str) -> str:
        return f"{probe}/{self.directory}/{label[:4]}/{label[5:7]}"

    def file_stem(self, probe: str, label: str) -> str:
        return f"{probe}_{self.stem}_{label.replace('-', '')}"


_FGM = _Product("fgm", "fgm_srvy_l2", "fgm/srvy/l2", "fgm_srvy_l2", segmented=False)
_DIS = _Product(
    "dis", "fpi_fast_l2_dis-moms", "fpi/fast/l2/dis-moms", "fpi_fast_l2_dis-moms", segmented=True
)
_DES = _Product(
    "des", "fpi_fast_l2_des-moms", "fpi/fast/l2/des-moms", "fpi_fast_l2_des-moms", segmented=True
)

#: First day of each product, from the NASA SPASE records of the SPDF datasets.
_COVERAGE_START: dict[tuple[str, str], str] = {
    **{("fgm", probe): "2015-09-01" for probe in PROBES},
    **{
        (key, probe): start
        for key in ("dis", "des")
        for probe, start in (
            ("mms1", "2015-07-15"),
            ("mms2", "2015-06-22"),
            ("mms3", "2015-05-06"),
            ("mms4", "2015-07-28"),
        )
    },
}

# Master CDFs: the FGM survey Epoch is an "interval centered time tag (TBC)", so no
# reference is declared for it. The FPI survey Epoch is the begin time of each 4.5 s
# fast-survey sample.
_UTC: dict[str, Any] = {"time_scale": "UTC"}
_FPI_TIME: dict[str, Any] = {"time_scale": "UTC", "time_reference": "interval_start"}

_FIELD = VariableSchema(
    "magnetic_field",
    _XYZ,
    "nT",
    frame="GSE",
    description="FGM survey magnetic field (8 or 16 samples/s) in GSE; all records, "
    "with the FGM quality flag.",
    quality="data_quality",
    **_UTC,
)
_POSITION = VariableSchema(
    "position",
    _XYZ,
    "km",
    frame="GSE",
    description="Definitive spacecraft position from the Earth in GSE, 30-second cadence.",
    **_UTC,
)


def _moments(species: str, label: str) -> tuple[VariableSchema, ...]:
    def schema(
        name: str, dims: tuple[str, ...], units: str, text: str, **extra: Any
    ) -> VariableSchema:
        return VariableSchema(
            f"{species}_{name}",
            dims,
            units,
            description=f"FPI fast-survey {label} {text}",
            quality="data_quality",
            **extra,
            **_FPI_TIME,
        )

    return (
        schema("density", ("time",), "cm^-3", "number density."),
        schema("velocity", _XYZ, "km/s", "bulk velocity in GSE.", frame="GSE"),
        schema("temperature_parallel", ("time",), "eV", "temperature parallel to B."),
        schema("temperature_perpendicular", ("time",), "eV", "temperature perpendicular to B."),
        schema(
            "energy_flux",
            _SPECTRUM,
            "eV/(cm^2 s sr eV)",
            "omnidirectional differential energy flux versus energy; the energy table is "
            "the (time, energy_bin) coordinate 'energy' in eV.",
            log_scale=True,
            log_dims=("energy",),
        ),
    )


_ION = _moments("ion", "ion (DIS)")
_ELECTRON = _moments("electron", "electron (DES)")
MMS_FGM_SCHEMA = InstrumentSchema("mms", "fgm", (_FIELD, _POSITION))
MMS_FPI_SCHEMA = InstrumentSchema("mms", "fpi", _ION + _ELECTRON)

_GUIDE = {
    "ja": """# MMS FGM・FPI

Magnetospheric Multiscale（MMS）の4機（`mms1`〜`mms4`）の磁場（FGM）と、
イオン・電子のモーメント（FPIのfast survey）を、NASA SPDFのCDFから観測時刻のまま読みます。
磁気圏界面・磁気リコネクション・バウショックなど、地球近傍のプラズマ境界を見るためのデータです。

- `fgm.magnetic_field`：survey磁場（nT、GSE、毎秒8または16点）。全記録を返し、
  `data_quality`座標にFGMの品質フラグ（0が良好、0以外は使わない）を付けます。
- `fgm.position`：地球中心の探査機位置（km、GSE、30秒値）。`positions()`もこれを使います。
- `fpi.ion_*`、`fpi.electron_*`：`density`（cm^-3）、`velocity`（km/s、GSE）、
  `temperature_parallel`・`temperature_perpendicular`（eV）、`energy_flux`（全方向の微分エネルギーフラックス）。
  `data_quality`座標はFPIのerror flag（0が問題なし、ビットごとの意味を持つ整数）。
  時刻は4.5秒積算の開始時刻です。

FGMは1日1ファイル、FPIは1日を数個に分けたファイルです。
`plan()`で読むファイルとStoreでの状態を確認でき、`load(missing="warn")`で無い日と
その理由（未取得・配布元に無い・観測期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# MMS FGM and FPI

SOPRAN reads the magnetic field (FGM) and the fast-survey ion and electron moments (FPI) of
the four Magnetospheric Multiscale spacecraft (`mms1` to `mms4`) from the NASA SPDF CDF files
at the spacecraft observation times, for studies of the magnetopause, magnetic reconnection,
the bow shock and other plasma boundaries near the Earth.

- `fgm.magnetic_field`: survey magnetic field (nT, GSE, 8 or 16 samples/s). Every record is
  returned, with the FGM quality flag in the `data_quality` coordinate (0 good; do not use
  other values).
- `fgm.position`: spacecraft position from the Earth (km, GSE, 30 s). `positions()` uses it.
- `fpi.ion_*` and `fpi.electron_*`: `density` (cm^-3), `velocity` (km/s, GSE),
  `temperature_parallel` and `temperature_perpendicular` (eV), and `energy_flux`
  (omnidirectional differential energy flux). The `data_quality` coordinate holds the bitwise
  FPI error flags (0 means no known problem). Times mark the start of each 4.5 s sample.

FGM has one file per day; FPI splits a day into several files.
`plan()` lists the files a load reads and their state in the Store; `load(missing="warn")`
reports days without data and why (not downloaded, not in the archive, outside the coverage,
no records).

See the public documentation for details: {url}
""",
}


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"MMS guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.mms",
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
        source="sopran.missions.mms.examples",
    )


@dataclass(frozen=True)
class MmsVariable:
    """One MMS variable read from the SPDF CDF files of one spacecraft."""

    probe: MmsProbe
    instrument: str
    schema_definition: VariableSchema
    product: _Product
    cdf_suffix: str
    quality_suffix: str | None = None
    energy_suffix: str | None = None
    #: Number of leading components kept from a stored vector (FGM adds |B| and |r|).
    components: int = 3

    @property
    def name(self) -> str:
        return self.schema_definition.name

    @property
    def dataset_id(self) -> str:
        return f"mms.{self.probe.name}.{self.instrument}.{self.name}"

    @property
    def provider_dataset(self) -> str:
        return self.product.dataset_id(self.probe.name)

    @property
    def cdf_name(self) -> str:
        return f"{self.probe.name}_{self.cdf_suffix}"

    @property
    def quality_name(self) -> str | None:
        return None if self.quality_suffix is None else f"{self.probe.name}_{self.quality_suffix}"

    @property
    def _mission(self) -> Mms:
        return self.probe.mission

    def schema(self) -> VariableSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        schema = self.schema_definition
        return InfoPage(
            title=self.dataset_id,
            lines=(
                f"description: {schema.description}",
                f"dims: {', '.join(schema.dims)}",
                f"units: {schema.units}",
                f"frame: {schema.frame or 'none'}",
                f"time: {schema.time_label()}",
                f"quality: {self.quality_name or 'none'}",
                f"source: NASA SPDF {self.provider_dataset} variable {self.cdf_name}",
                f"coverage: from {self._coverage_start}",
            ),
        )

    @property
    def _coverage_start(self) -> str:
        return _COVERAGE_START[(self.product.key, self.probe.name)]

    def guide(self, *, language: str = "ja") -> GuidePage:
        return cast("_MmsInstrument", getattr(self.probe, self.instrument)).guide(language=language)

    def example(self) -> GuidePage:
        if self.schema_definition.dims == _SPECTRUM:
            plot = 'data.spectrogram(y="energy").show()'
        else:
            plot = "data.plot()"
        return _example_page(
            f"MMS {self.probe.name.upper()} {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2015-10-16T13:00", "2015-10-16T13:10"))
endpoint = view.mms.{self.probe.name}.{self.instrument}.{self.name}
print(endpoint.plan())          # files, Store status, provider URLs
data = endpoint.load(missing="warn")
data.missing                    # days without data and why
{plot}
""",
        )

    def plan(
        self, time: TimeRange | None = None, *, download: DownloadMode | None = None
    ) -> LoadPlan:
        """Files a ``load()`` over ``time`` reads and where they are now (no network)."""

        selected = self._mission._selected(time, self.dataset_id)
        inside, outside = _coverage(selected, self._coverage_start, self.provider_dataset)
        files = self._mission.files
        planned = [self._unavailable(unit) for unit in outside]
        labels = inside.days() if inside is not None else ()
        for label in labels:
            planned.extend(self._planned_day(label, _clip(day(label), cast(TimeRange, inside))))
        folders = sorted({self.product.folder(self.probe.name, label) for label in labels})
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"provider_dataset": self.provider_dataset, "variable": self.cdf_name},
            download=self._mission._policy(download),
            remote_directories=tuple(f"{files.base_url}{folder}/" for folder in folders),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Return native UTC records and any corresponding provider quality flags.

        Days without data are listed in ``result.availability`` with a reason;
        ``missing="warn"`` warns and ``missing="error"`` raises for them.
        """

        validate_missing_mode(missing)
        selected = self._mission._selected(time, self.dataset_id)
        policy = self._mission._policy(download)
        inside, outside = _coverage(selected, self._coverage_start, self.provider_dataset)
        units = list(outside)
        arrays: list[xr.DataArray] = []
        paths: list[Path] = []
        listings: dict[str, tuple[str, ...]] = {}
        for label in inside.days() if inside is not None else ():
            window = _clip(day(label), cast(TimeRange, inside))
            found, absent = self._day_paths(label, window, policy, listings)
            if absent is not None:
                units.append(absent)
                continue
            day_arrays = [self._read(path) for path in found]
            arrays.extend(day_arrays)
            paths.extend(found)
            if not any(_has_records(array, window) for array in day_arrays):
                units.append(MissingUnit(window, "no_records", self._display(label)))
        units.sort(key=lambda unit: unit.time.start if unit.time is not None else selected.start)
        data = select_cdf_interval(arrays, selected) if arrays else self._empty()
        schema = self.schema()
        data.name = schema.name
        data.attrs.update(
            units=schema.units,
            dataset_id=self.provider_dataset,
            source_variable=self.cdf_name,
            time_scale="UTC",
        )
        if schema.time_reference is not None:
            data.attrs["time_reference"] = schema.time_reference
        if schema.frame is not None:
            data.attrs["frame"] = schema.frame
        if self.name == "position":
            data.attrs["origin"] = "EARTH"
        availability = Availability(selected, tuple(units))
        availability.report(missing, label=f"{self.dataset_id} ({self.provider_dataset})")
        return SopranArray(
            schema.name, selected, schema, tuple(paths), xr=data, availability=availability
        )

    # Files.

    def _display(self, label: str, segment: str = "") -> str:
        folder = self.product.folder(self.probe.name, label)
        stem = self.product.file_stem(self.probe.name, label)
        wildcard = segment or ("??????" if self.product.segmented else "")
        return f"{folder}/{stem}{wildcard}_v*.cdf"

    def _pattern(self, label: str, segment: str | None = None) -> re.Pattern[str]:
        """Versions of one day's file, or of one FPI segment when ``segment`` is given."""

        stem = self.product.file_stem(self.probe.name, label)
        if segment is not None:
            stem += segment
        return re.compile(re.escape(stem) + _VERSION)

    def _segments(self, label: str, names: tuple[str, ...] | set[str]) -> set[str]:
        """Start times (``hhmmss``) of the FPI segment files of ``label`` among ``names``."""

        stem = self.product.file_stem(self.probe.name, label)
        pattern = re.compile(re.escape(stem) + r"(\d{6})" + _VERSION)
        return {match[1] for name in names if (match := pattern.fullmatch(name))}

    def _local_names(self, folder: str) -> set[str]:
        names: set[str] = set()
        for directory in self._mission.files.locations(folder):
            if directory.is_dir():
                names.update(path.name for path in directory.iterdir() if path.is_file())
        return names

    def _planned_day(self, label: str, window: TimeRange) -> list[PlannedFile]:
        files = self._mission.files
        folder = self.product.folder(self.probe.name, label)
        if self.product.segmented:
            segments = _overlapping(self._segments(label, self._local_names(folder)), label, window)
            if segments:
                return [
                    files.planned_versioned(
                        folder,
                        self._pattern(label, segment),
                        self._display(label, segment).rsplit("/", 1)[1],
                        time=day(label),
                    )
                    for segment in segments
                ]
        display = self._display(label).rsplit("/", 1)[1]
        return [files.planned_versioned(folder, self._pattern(label), display, time=day(label))]

    def _day_paths(
        self,
        label: str,
        window: TimeRange,
        download: DownloadMode,
        listings: MutableMapping[str, tuple[str, ...]],
    ) -> tuple[list[Path], MissingUnit | None]:
        """Newest files covering ``window`` of one day, or why there are none."""

        files = self._mission.files
        folder = self.product.folder(self.probe.name, label)
        if not self.product.segmented:
            result = files.resolve_versioned(
                folder,
                self._pattern(label),
                download=download,
                listings=listings,
                display=self._display(label).rsplit("/", 1)[1],
            )
            if result.path is not None:
                return [result.path], None
            return [], result.missing_unit(window)
        segments: set[str] = set()
        if download != "always":
            segments |= self._segments(label, self._local_names(folder))
        if download != "never":
            if folder not in listings:
                listings[folder] = list_archive_files(
                    f"{files.base_url}{folder}/", timeout_seconds=files.timeout_seconds
                )
            segments |= self._segments(label, listings[folder])
        if not segments:
            reason: MissingReason = "not_downloaded" if download == "never" else "not_in_archive"
            return [], MissingUnit(window, reason, self._display(label))
        overlapping = _overlapping(segments, label, window)
        if not overlapping:
            return [], MissingUnit(window, "no_records", self._display(label))
        paths: list[Path] = []
        for segment in overlapping:
            result = files.resolve_versioned(
                folder,
                self._pattern(label, segment),
                download=download,
                listings=listings,
                display=self._display(label, segment).rsplit("/", 1)[1],
            )
            if result.path is not None:
                paths.append(result.path)
        if not paths:
            return [], MissingUnit(window, "not_in_archive", self._display(label))
        return paths, None

    def _unavailable(self, unit: MissingUnit) -> PlannedFile:
        assert unit.time is not None
        relative = self._display(unit.time.start.date().isoformat())
        return PlannedFile(
            provider_path=relative,
            status="unavailable",
            raw_path=self._mission.files.raw_relative(relative),
            time=unit.time,
            note=unit.detail,
        )

    # Reading.

    def _array(
        self, values: np.ndarray, times: np.ndarray, energy: np.ndarray | None = None
    ) -> xr.DataArray:
        import xarray as xr

        dims = self.schema().dims
        if dims == _XYZ:
            vectors = _rows(values, times.size, 3)[:, : self.components]
            return xr.DataArray(
                vectors, dims=_XYZ, coords={"time": times, "component": ["x", "y", "z"]}
            )
        if dims == _SPECTRUM:
            assert energy is not None
            return xr.DataArray(
                values,
                dims=_SPECTRUM,
                coords={
                    "time": times,
                    "energy_bin": np.arange(values.shape[1]),
                    "energy": (_SPECTRUM, energy, {"units": "eV"}),
                },
            )
        return xr.DataArray(values.reshape(-1), dims=("time",), coords={"time": times})

    def _empty(self) -> xr.DataArray:
        times = np.empty(0, dtype="datetime64[ns]")
        dims = self.schema().dims
        if dims == _SPECTRUM:
            data = self._array(np.empty((0, 0)), times, np.empty((0, 0)))
        else:
            data = self._array(np.empty((0, 3) if dims == _XYZ else 0), times)
        if self.quality_name is not None:
            data = data.assign_coords(data_quality=("time", np.empty(0)))
        return data

    def _read(self, path: Path) -> xr.DataArray:
        cdf = open_cdf(path, extra="mms")
        epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
        if not isinstance(epoch, str):
            raise DecodeError(f"{self.cdf_name} in {path} has no CDF epoch dependency")
        times = cdf_epoch(cdf, epoch)
        values = cdf_values(cdf, self.cdf_name, rows=times.size)
        energy = None
        if self.energy_suffix is not None:
            values = _rows(values, times.size, 0)
            name = f"{self.probe.name}_{self.energy_suffix}"
            energy = _energy_table(cdf, name, values.shape, path)
        elif self.schema().dims == _XYZ and _rows(values, times.size, 3).shape[1] < 3:
            raise DecodeError(f"{self.cdf_name} in {path} has fewer than 3 components")
        data = self._array(values, times, energy)
        if self.quality_name is not None:
            flags = cdf_values(cdf, self.quality_name, rows=times.size).reshape(-1)
            data = data.assign_coords(
                data_quality=("time", flags, {"source_variable": self.quality_name})
            )
        valid = ~np.isnat(times)
        return data if bool(valid.all()) else data.isel(time=np.flatnonzero(valid))


def _rows(values: np.ndarray, rows: int, width: int) -> np.ndarray:
    """``values`` as ``(rows, n)``; an empty file gives ``(0, width)``."""

    if rows == 0:
        return np.empty((0, width))
    return values.reshape(rows, -1)


def _energy_table(cdf: CDF, name: str, shape: tuple[int, ...], path: Path) -> np.ndarray:
    """The ``(time, energy_bin)`` energy table, broadcast from a fixed table when needed."""

    raw = cdf_raw(cdf, name).astype(float)
    fill = cdf.varattsget(name).get("FILLVAL")
    if fill is not None:
        raw[np.isclose(raw, float(np.asarray(fill).reshape(-1)[0]), rtol=1e-6, atol=0.0)] = np.nan
    if raw.shape == shape:
        return raw
    if raw.size == shape[1]:
        return np.broadcast_to(raw.reshape(1, -1), shape).copy()
    raise DecodeError(f"{name} in {path} has shape {raw.shape}; expected {shape}")


class _MmsInstrument:
    name: str
    title: str
    schema_definition: InstrumentSchema

    def __init__(self, probe: MmsProbe) -> None:
        self.probe = probe

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"MMS.{self.probe.name.upper()}.{self.name.upper()}",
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
            f"MMS {self.probe.name.upper()} {self.name.upper()} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2015-10-16T13:00", "2015-10-16T13:10"))
data = view.mms.{self.probe.name}.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, MmsVariable]:
        return {
            variable.name: getattr(self, variable.name)
            for variable in self.schema_definition.variables
        }


class MmsFgm(_MmsInstrument):
    name = "fgm"
    title = "MMS FGM"
    schema_definition = MMS_FGM_SCHEMA

    def __init__(self, probe: MmsProbe) -> None:
        super().__init__(probe)
        self.magnetic_field = MmsVariable(
            probe, "fgm", _FIELD, _FGM, "fgm_b_gse_srvy_l2", "fgm_flag_srvy_l2"
        )
        self.position = MmsVariable(probe, "fgm", _POSITION, _FGM, "fgm_r_gse_srvy_l2")


class MmsFpi(_MmsInstrument):
    name = "fpi"
    title = "MMS FPI"
    schema_definition = MMS_FPI_SCHEMA

    def __init__(self, probe: MmsProbe) -> None:
        super().__init__(probe)
        ion = _moment_variables(probe, _ION, _DIS, "dis")
        electron = _moment_variables(probe, _ELECTRON, _DES, "des")
        (
            self.ion_density,
            self.ion_velocity,
            self.ion_temperature_parallel,
            self.ion_temperature_perpendicular,
            self.ion_energy_flux,
        ) = ion
        (
            self.electron_density,
            self.electron_velocity,
            self.electron_temperature_parallel,
            self.electron_temperature_perpendicular,
            self.electron_energy_flux,
        ) = electron


def _moment_variables(
    probe: MmsProbe, schemas: tuple[VariableSchema, ...], product: _Product, species: str
) -> tuple[MmsVariable, MmsVariable, MmsVariable, MmsVariable, MmsVariable]:
    density, velocity, parallel, perpendicular, flux = schemas
    flag = f"{species}_errorflags_fast"

    def variable(schema: VariableSchema, suffix: str, energy: str | None = None) -> MmsVariable:
        return MmsVariable(probe, "fpi", schema, product, f"{species}_{suffix}", flag, energy)

    return (
        variable(density, "numberdensity_fast"),
        variable(velocity, "bulkv_gse_fast"),
        variable(parallel, "temppara_fast"),
        variable(perpendicular, "tempperp_fast"),
        variable(flux, "energyspectr_omni_fast", f"{species}_energy_fast"),
    )


class MmsProbe:
    """One MMS spacecraft (``mms1`` to ``mms4``) and its FGM and FPI endpoints."""

    def __init__(self, mission: Mms, name: str) -> None:
        self.mission = mission
        self.name = name
        self.fgm = MmsFgm(self)
        self.fpi = MmsFpi(self)

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"MMS.{self.name.upper()}",
            lines=(
                f"spacecraft: {self.name.upper()}",
                "fgm: survey magnetic field and definitive position in GSE",
                "fpi: fast-survey ion (DIS) and electron (DES) moments and spectra",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language)

    def example(self) -> GuidePage:
        return self.mission.example()

    def instruments(self) -> tuple[_MmsInstrument, ...]:
        return (self.fgm, self.fpi)

    def schema(self) -> InstrumentSchema:
        """Every variable of the spacecraft's FGM and FPI products."""

        return InstrumentSchema(
            mission="mms",
            instrument=self.name,
            variables=tuple(
                variable
                for instrument in self.instruments()
                for variable in instrument.schema_definition.variables
            ),
        )

    def positions(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> Positions:
        """Spacecraft positions (geocentric GSE, km) from the FGM survey files."""

        array = self.fgm.position.load(time, download=download, missing=missing)
        return Positions.from_array(
            array, name=f"mms.{self.name}", definition="spacecraft", origin="EARTH"
        )


class Mms:
    """FGM magnetic field and FPI plasma moments of the four MMS spacecraft."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "mms", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.mms1 = MmsProbe(self, "mms1")
        self.mms2 = MmsProbe(self, "mms2")
        self.mms3 = MmsProbe(self, "mms3")
        self.mms4 = MmsProbe(self, "mms4")

    @classmethod
    def from_view(cls, view: View) -> Mms:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def probes(self) -> tuple[MmsProbe, ...]:
        return (self.mms1, self.mms2, self.mms3, self.mms4)

    def info(self) -> InfoPage:
        return InfoPage(
            title="MMS",
            lines=(
                *(f"{probe}: {probe.upper()} FGM and FPI" for probe in PROBES),
                "fgm: FGM survey magnetic field and position in GSE (MMS<n>_FGM_SRVY_L2)",
                "fpi: FPI fast-survey ion and electron moments "
                "(MMS<n>_FPI_FAST_L2_DIS-MOMS, MMS<n>_FPI_FAST_L2_DES-MOMS)",
                "source: NASA SPDF CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("MMS", language)

    def example(self) -> GuidePage:
        return _example_page(
            "MMS Example",
            """
import sopran as spn

view = spn.view(time=spn.period("2015-10-16T13:00", "2015-10-16T13:10"))
field = view.mms.mms1.fgm.magnetic_field.load()
ions = view.mms.mms1.fpi.ion_energy_flux.load()
electrons = view.mms.mms1.fpi.electron_density.load()
field.to_xarray().data_quality
ions.spectrogram(y="energy").show()
""",
        )

    def endpoints(self) -> dict[str, MmsVariable]:
        """Every loadable variable, keyed by its attribute path (``"mms1.fgm.magnetic_field"``)."""

        return {
            f"{probe.name}.{instrument.name}.{name}": endpoint
            for probe in self.probes()
            for instrument in probe.instruments()
            for name, endpoint in instrument.variables().items()
        }

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2015-10-16T13:00", "2015-10-16T13:10")), '
                "or use spn.view(time=...).mms"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


def _coverage(
    selected: TimeRange, first: str, dataset: str
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the dataset's coverage and the days before it."""

    start = day(first).start
    outside = tuple(
        MissingUnit(_clip(day(label), selected), "outside_coverage", f"{dataset} starts {first}")
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


def _clip(window: TimeRange, selected: TimeRange) -> TimeRange:
    return TimeRange(max(window.start, selected.start), min(window.stop, selected.stop))


def _overlapping(segments: set[str], label: str, window: TimeRange) -> list[str]:
    """FPI segments of day ``label`` that can hold records inside ``window``.

    A segment holds records from its start until the next segment starts (or the
    day ends), so only the last segment starting at or before ``window`` and those
    starting inside it are read.
    """

    ordered = sorted(segments)
    starts = [_segment_start(label, segment) for segment in ordered]
    chosen = []
    for index, (segment, start) in enumerate(zip(ordered, starts, strict=True)):
        following = starts[index + 1] if index + 1 < len(starts) else None
        if start < window.stop and (following is None or following > window.start):
            chosen.append(segment)
    return chosen


def _segment_start(label: str, segment: str) -> datetime:
    window = day(label)
    return window.start.replace(
        hour=int(segment[:2]), minute=int(segment[2:4]), second=int(segment[4:6])
    )


def _has_records(array: xr.DataArray, window: TimeRange) -> bool:
    times = array["time"].values
    lower = np.datetime64(window.start.replace(tzinfo=None), "ns")
    upper = np.datetime64(window.stop.replace(tzinfo=None), "ns")
    return bool(np.any((times >= lower) & (times < upper)))


__all__ = [
    "MMS_FGM_SCHEMA",
    "MMS_FPI_SCHEMA",
    "PROBES",
    "Mms",
    "MmsFgm",
    "MmsFpi",
    "MmsProbe",
    "MmsVariable",
]
