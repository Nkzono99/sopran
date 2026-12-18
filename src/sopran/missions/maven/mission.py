"""MAVEN MAG, SWIA and SWEA level-2 data from NASA SPDF."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.availability import (
    Availability,
    MissingMode,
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

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/maven/"
_DOCS = public_doc_urls("data/maven/")
_LANGUAGES = ("ja", "en")
_XYZ = ("time", "component")
_SPECTRUM = ("time", "energy_bin")
MavenDataset = Literal[
    "mvn_mag_l2-sunstate-1sec",
    "mvn_swi_l2_onboardsvymom",
    "mvn_swi_l2_onboardsvyspec",
    "mvn_swe_l2_svyspec",
]
#: SPDF directory of each dataset; files sit in ``<directory>/<YYYY>/<MM>/``.
_DIRECTORIES: dict[str, str] = {
    "mvn_mag_l2-sunstate-1sec": "mag/l2/sunstate-1sec/cdfs",
    "mvn_swi_l2_onboardsvymom": "swia/l2/onboardsvymom",
    "mvn_swi_l2_onboardsvyspec": "swia/l2/onboardsvyspec",
    "mvn_swe_l2_svyspec": "swea/l2/svyspec",
}
#: First day of each dataset, from the NASA SPASE records of the SPDF datasets.
_COVERAGE_START: dict[str, str] = {
    "mvn_mag_l2-sunstate-1sec": "2014-10-10",
    "mvn_swi_l2_onboardsvymom": "2014-03-19",
    "mvn_swi_l2_onboardsvyspec": "2014-03-19",
    "mvn_swe_l2_svyspec": "2014-03-19",
}
#: Fixed energy table of each spectrum dataset (non-record-varying CDF variable).
_ENERGY_TABLES: dict[str, str] = {
    "mvn_swi_l2_onboardsvyspec": "energy_spectra",
    "mvn_swe_l2_svyspec": "energy",
}

# Master CDFs: MAG sunstate-1sec "epoch" (TT2000) tags 1-s samples of the outboard sensor
# in Sun-State coordinates (SPASE: "Outboard Magnetic Field Vector, Sun-State, SS"), the
# MAVEN name of the Mars-centered solar orbital (MSO) frame. SWIA epoch is "Time, start of
# sample"; SWEA epoch is "Time, center of sample". Their cadence depends on the
# telemetry mode, so no fixed integration interval is declared.
_MAG_TIME: dict[str, Any] = {"time_scale": "UTC"}
_SWIA_TIME: dict[str, Any] = {"time_scale": "UTC", "time_reference": "interval_start"}
_SWEA_TIME: dict[str, Any] = {"time_scale": "UTC", "time_reference": "interval_center"}

_FIELD = VariableSchema(
    "magnetic_field",
    _XYZ,
    "nT",
    frame="MSO",
    description="MAG outboard magnetic field, 1-s samples in Sun-State (MSO) coordinates.",
    **_MAG_TIME,
)
_POSITION = VariableSchema(
    "position",
    _XYZ,
    "km",
    frame="MSO",
    description="Spacecraft position from Mars in Sun-State (MSO) coordinates (MAG files).",
    **_MAG_TIME,
)
_ION_DENSITY = VariableSchema(
    "ion_density",
    ("time",),
    "cm^-3",
    description="SWIA onboard ion density, computed assuming all ions are protons.",
    quality="data_quality",
    **_SWIA_TIME,
)
_ION_VELOCITY = VariableSchema(
    "ion_velocity",
    _XYZ,
    "km/s",
    frame="MSO",
    description="SWIA onboard ion bulk velocity.",
    quality="data_quality",
    **_SWIA_TIME,
)
_ION_TEMPERATURE = VariableSchema(
    "ion_temperature",
    _XYZ,
    "eV",
    frame="MSO",
    description="SWIA onboard ion temperature along the MSO axes.",
    quality="data_quality",
    **_SWIA_TIME,
)
_ION_ENERGY_FLUX = VariableSchema(
    "ion_energy_flux",
    _SPECTRUM,
    "eV/(cm^2 s sr eV)",
    description=(
        "SWIA onboard survey ion differential energy flux; the energy table is the "
        "(time, energy_bin) coordinate 'energy' in eV."
    ),
    log_scale=True,
    log_dims=("energy",),
    **_SWIA_TIME,
)
_ELECTRON_ENERGY_FLUX = VariableSchema(
    "electron_energy_flux",
    _SPECTRUM,
    "eV/(cm^2 s sr eV)",
    description=(
        "SWEA survey electron differential energy flux; the energy table is the "
        "(time, energy_bin) coordinate 'energy' in eV."
    ),
    log_scale=True,
    log_dims=("energy",),
    quality="data_quality",
    **_SWEA_TIME,
)
MAVEN_MAG_SCHEMA = InstrumentSchema("maven", "mag", (_FIELD, _POSITION))
MAVEN_SWIA_SCHEMA = InstrumentSchema(
    "maven", "swia", (_ION_DENSITY, _ION_VELOCITY, _ION_TEMPERATURE, _ION_ENERGY_FLUX)
)
MAVEN_SWEA_SCHEMA = InstrumentSchema("maven", "swea", (_ELECTRON_ENERGY_FLUX,))

_GUIDE = {
    "ja": """# MAVEN MAG・SWIA・SWEA

火星周回機MAVENの磁場（MAG）、イオン（SWIA）、電子（SWEA）のlevel 2データを、
NASA SPDFの日別CDF（`<YYYY>/<MM>/`のフォルダ、`_vNN_rNN`の版）から観測時刻のまま読みます。
火星と太陽風・電離圏の相互作用を見るためのデータです。

- `mag.magnetic_field`、`mag.position`：1秒値のアウトボード磁場（nT）と、火星中心の
  探査機位置（km）。配布元のSun-State（SS）座標で、これはMSO座標です。
  SPDFのMAGファイルは2014-10-10から2019-02-15までです。
- `swia.ion_density`、`swia.ion_velocity`（MSO）、`swia.ion_temperature`（MSO軸）：
  搭載計算のモーメント（`onboardsvymom`）。密度は全イオンを陽子とみなした値です。
  `data_quality`座標は`quality_flag`（1が良好、0が不良）。時刻は積算の開始です。
- `swia.ion_energy_flux`：搭載のサーベイスペクトル（`onboardsvyspec`）。
- `swea.electron_energy_flux`：サーベイスペクトル（`svyspec`）。`data_quality`座標は
  `quality`（2が良好、1が不明、0が低エネルギー側の異常）。時刻は積算の中心です。

`plan()`で読むファイルとStoreでの状態を確認でき、`load(missing="warn")`で無い日と
その理由（未取得・配布元に無い・観測期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# MAVEN MAG, SWIA and SWEA

SOPRAN reads MAVEN level-2 magnetic field (MAG), ion (SWIA) and electron (SWEA) data from
the daily NASA SPDF CDF files (`<YYYY>/<MM>/` folders, `_vNN_rNN` versions) at the
spacecraft observation times, for studies of the interaction of Mars with the solar wind.

- `mag.magnetic_field`, `mag.position`: 1-s outboard magnetic field (nT) and spacecraft
  position from Mars (km) in the provider's Sun-State (SS) coordinates, which are MSO.
  The SPDF MAG files span 2014-10-10 to 2019-02-15.
- `swia.ion_density`, `swia.ion_velocity` (MSO), `swia.ion_temperature` (MSO axes): onboard
  moments (`onboardsvymom`); the density assumes all ions are protons. The `data_quality`
  coordinate holds `quality_flag` (1 good, 0 bad). Times mark the start of each sample.
- `swia.ion_energy_flux`: onboard survey spectra (`onboardsvyspec`).
- `swea.electron_energy_flux`: survey spectra (`svyspec`). The `data_quality` coordinate
  holds `quality` (2 good, 1 unknown, 0 low-energy anomaly). Times mark the sample center.

`plan()` lists the files a load reads and their state in the Store; `load(missing="warn")`
reports days without data and why (not downloaded, not in the archive, outside the coverage,
no records).

See the public documentation for details: {url}
""",
}


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"MAVEN guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.maven",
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
        source="sopran.missions.maven.examples",
    )


def daily_relative(dataset: str, label: str) -> tuple[str, str, str]:
    """Month folder, file stem and display pattern of one day's MAVEN CDF."""

    folder = f"{_DIRECTORIES[dataset]}/{label[:4]}/{label[5:7]}"
    stem = f"{dataset}_{label.replace('-', '')}"
    return folder, stem, f"{stem}_v*_r*.cdf"


def version_pattern(stem: str) -> re.Pattern[str]:
    """``<stem>_vNN_rNN.cdf`` with the version in group 1 (revisions break ties by name)."""

    return re.compile(rf"{re.escape(stem)}_v(\d+)_r\d+\.cdf")


@dataclass(frozen=True)
class MavenVariable:
    """One MAVEN variable read from the daily SPDF CDF files."""

    mission: Maven
    instrument: str
    schema_definition: VariableSchema
    dataset: MavenDataset
    cdf_name: str
    quality_name: str | None = None

    @property
    def name(self) -> str:
        return self.schema_definition.name

    @property
    def dataset_id(self) -> str:
        return f"maven.{self.instrument}.{self.name}"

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
                f"source: NASA SPDF {self.dataset.upper()} variable {self.cdf_name}",
                f"coverage: from {_COVERAGE_START[self.dataset]}",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return cast("_MavenInstrument", getattr(self.mission, self.instrument)).guide(
            language=language
        )

    def example(self) -> GuidePage:
        if self.schema_definition.dims == _SPECTRUM:
            plot = 'data.spectrogram(y="energy").show()'
        else:
            plot = "data.plot()"
        return _example_page(
            f"MAVEN {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2015-03-08T00:00", "2015-03-08T06:00"))
endpoint = view.maven.{self.instrument}.{self.name}
print(endpoint.plan())          # files, Store status, provider URLs
data = endpoint.load(missing="warn")
data.missing                    # days without data and why
{plot}
""",
        )

    def plan(
        self, time: TimeRange | None = None, *, download: DownloadMode | None = None
    ) -> LoadPlan:
        """Daily files a ``load()`` over ``time`` reads and where they are now (no network)."""

        selected = self.mission._selected(time, self.dataset_id)
        inside, outside = _coverage(selected, self.dataset)
        files = self.mission.files
        planned = [_unavailable(files, self.dataset, unit) for unit in outside]
        months: set[str] = set()
        if inside is not None:
            for label in inside.days():
                folder, stem, display = daily_relative(self.dataset, label)
                months.add(folder)
                planned.append(
                    files.planned_versioned(folder, version_pattern(stem), display, time=day(label))
                )
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"provider_dataset": self.dataset.upper(), "variable": self.cdf_name},
            download=self.mission._policy(download),
            remote_directories=tuple(f"{_BASE}{folder}/" for folder in sorted(months)),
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
        selected = self.mission._selected(time, self.dataset_id)
        policy = self.mission._policy(download)
        inside, outside = _coverage(selected, self.dataset)
        units = list(outside)
        arrays: list[xr.DataArray] = []
        paths: list[Path] = []
        if inside is not None:
            found, absent = _daily_paths(self.mission.files, self.dataset, inside, policy)
            units.extend(absent)
            for path in found:
                array = self._read(path)
                arrays.append(array)
                paths.append(path)
                unit = _no_records(array, path, inside, self.dataset)
                if unit is not None:
                    units.append(unit)
        units.sort(key=lambda unit: unit.time.start if unit.time is not None else selected.start)
        data = select_cdf_interval(arrays, selected) if arrays else self._empty()
        schema = self.schema()
        data.name = schema.name
        data.attrs.update(
            units=schema.units,
            dataset_id=self.dataset.upper(),
            source_variable=self.cdf_name,
            time_scale="UTC",
        )
        if schema.time_reference is not None:
            data.attrs["time_reference"] = schema.time_reference
        if schema.frame is not None:
            data.attrs["frame"] = schema.frame
        if self.name == "position":
            data.attrs["origin"] = "MARS"
        availability = Availability(selected, tuple(units))
        availability.report(missing, label=f"{self.dataset_id} ({self.dataset.upper()})")
        return SopranArray(
            schema.name, selected, schema, tuple(paths), xr=data, availability=availability
        )

    def _array(
        self, values: np.ndarray, times: np.ndarray, energy: np.ndarray | None = None
    ) -> xr.DataArray:
        import xarray as xr

        dims = self.schema().dims
        if dims == _XYZ:
            return xr.DataArray(
                values.reshape(-1, 3),
                dims=_XYZ,
                coords={"time": times, "component": ["x", "y", "z"]},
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
        cdf = open_cdf(path, extra="maven")
        epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
        if not isinstance(epoch, str):
            raise DecodeError(f"{self.cdf_name} in {path} has no CDF epoch dependency")
        times = cdf_epoch(cdf, epoch)
        values = cdf_values(cdf, self.cdf_name, rows=times.size)
        energy = None
        if self.dataset in _ENERGY_TABLES:
            values = values.reshape(times.size, -1)
            energy = _energy_table(cdf, _ENERGY_TABLES[self.dataset], values.shape, path)
        data = self._array(values, times, energy)
        if self.quality_name is not None:
            flags = cdf_values(cdf, self.quality_name, rows=times.size).reshape(-1)
            data = data.assign_coords(
                data_quality=("time", flags, {"source_variable": self.quality_name})
            )
        valid = ~np.isnat(times)
        return data if bool(valid.all()) else data.isel(time=np.flatnonzero(valid))


def _energy_table(cdf: CDF, name: str, shape: tuple[int, ...], path: Path) -> np.ndarray:
    """The ``(time, energy_bin)`` energy table, broadcast from a fixed table when needed."""

    raw = cdf_raw(cdf, name).astype(float)
    fill = cdf.varattsget(name).get("FILLVAL")
    if fill is not None:
        raw[np.isclose(raw, float(np.asarray(fill).reshape(-1)[0]), rtol=1e-6, atol=0.0)] = np.nan
    if raw.size == shape[1]:
        return np.broadcast_to(raw.reshape(1, -1), shape).copy()
    if raw.shape == shape:
        return raw
    raise DecodeError(f"{name} in {path} has shape {raw.shape}; expected {shape[1]} energies")


class _MavenInstrument:
    name: str
    title: str
    schema_definition: InstrumentSchema

    def __init__(self, mission: Maven) -> None:
        self.mission = mission

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"MAVEN.{self.name.upper()}",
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
            f"MAVEN {self.name.upper()} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2015-03-08T00:00", "2015-03-08T06:00"))
data = view.maven.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, MavenVariable]:
        return {
            variable.name: getattr(self, variable.name)
            for variable in self.schema_definition.variables
        }


class MavenMag(_MavenInstrument):
    name = "mag"
    title = "MAVEN MAG"
    schema_definition = MAVEN_MAG_SCHEMA

    def __init__(self, mission: Maven) -> None:
        super().__init__(mission)
        dataset: MavenDataset = "mvn_mag_l2-sunstate-1sec"
        self.magnetic_field = MavenVariable(mission, "mag", _FIELD, dataset, "OB_B")
        self.position = MavenVariable(mission, "mag", _POSITION, dataset, "POSN")


class MavenSwia(_MavenInstrument):
    name = "swia"
    title = "MAVEN SWIA"
    schema_definition = MAVEN_SWIA_SCHEMA

    def __init__(self, mission: Maven) -> None:
        super().__init__(mission)
        moments: MavenDataset = "mvn_swi_l2_onboardsvymom"
        self.ion_density = MavenVariable(
            mission, "swia", _ION_DENSITY, moments, "density", "quality_flag"
        )
        self.ion_velocity = MavenVariable(
            mission, "swia", _ION_VELOCITY, moments, "velocity_mso", "quality_flag"
        )
        self.ion_temperature = MavenVariable(
            mission, "swia", _ION_TEMPERATURE, moments, "temperature_mso", "quality_flag"
        )
        self.ion_energy_flux = MavenVariable(
            mission, "swia", _ION_ENERGY_FLUX, "mvn_swi_l2_onboardsvyspec", "spectra_diff_en_fluxes"
        )


class MavenSwea(_MavenInstrument):
    name = "swea"
    title = "MAVEN SWEA"
    schema_definition = MAVEN_SWEA_SCHEMA

    def __init__(self, mission: Maven) -> None:
        super().__init__(mission)
        self.electron_energy_flux = MavenVariable(
            mission,
            "swea",
            _ELECTRON_ENERGY_FLUX,
            "mvn_swe_l2_svyspec",
            "diff_en_fluxes",
            "quality",
        )


class Maven:
    """MAG field, SWIA ions and SWEA electrons on the spacecraft's original times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "maven", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.mag = MavenMag(self)
        self.swia = MavenSwia(self)
        self.swea = MavenSwea(self)

    @classmethod
    def from_view(cls, view: View) -> Maven:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def info(self) -> InfoPage:
        return InfoPage(
            title="MAVEN",
            lines=(
                "mag: MAG 1-s outboard field and position in Sun-State (MSO) coordinates",
                "swia: SWIA onboard ion moments and survey energy spectra",
                "swea: SWEA survey electron energy spectra",
                "source: NASA SPDF daily level-2 CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("MAVEN", language)

    def example(self) -> GuidePage:
        return _example_page(
            "MAVEN Example",
            """
import sopran as spn

view = spn.view(time=spn.period("2015-03-08T00:00", "2015-03-08T06:00"))
field = view.maven.mag.magnetic_field.load()
density = view.maven.swia.ion_density.load()
electrons = view.maven.swea.electron_energy_flux.load()
density.to_xarray().data_quality
electrons.spectrogram(y="energy").show()
""",
        )

    def endpoints(self) -> dict[str, MavenVariable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in (self.mag, self.swia, self.swea)
            for name, endpoint in instrument.variables().items()
        }

    def positions(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> Positions:
        """Spacecraft positions from Mars (MSO, km) taken from the MAG files."""

        array = self.mag.position.load(time, download=download, missing=missing)
        return Positions.from_array(array, name="maven", definition="spacecraft", origin="MARS")

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2015-03-08", "2015-03-09")), '
                "or use spn.view(time=...).maven"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


def _daily_paths(
    files: ArchiveFiles, dataset: str, time: TimeRange, download: DownloadMode
) -> tuple[list[Path], tuple[MissingUnit, ...]]:
    """Newest daily CDF per day of ``time`` and the days without one, with reasons."""

    paths: list[Path] = []
    missing: list[MissingUnit] = []
    listings: dict[str, tuple[str, ...]] = {}
    for label in time.days():
        folder, stem, display = daily_relative(dataset, label)
        result = files.resolve_versioned(
            folder, version_pattern(stem), download=download, listings=listings, display=display
        )
        if result.path is not None:
            paths.append(result.path)
        else:
            unit = result.missing_unit(day(label))
            if unit is not None:
                missing.append(unit)
    return paths, tuple(missing)


def _coverage(
    selected: TimeRange, dataset: str
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the dataset's coverage and the days before it."""

    first = _COVERAGE_START[dataset]
    start = day(first).start
    outside = tuple(
        MissingUnit(day(label), "outside_coverage", detail=f"{dataset.upper()} starts {first}")
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


def _unavailable(files: ArchiveFiles, dataset: str, unit: MissingUnit) -> PlannedFile:
    assert unit.time is not None
    folder, _stem, display = daily_relative(dataset, unit.time.start.date().isoformat())
    relative = f"{folder}/{display}"
    return PlannedFile(
        provider_path=relative,
        status="unavailable",
        raw_path=files.raw_relative(relative),
        time=unit.time,
        note=unit.detail,
    )


_DAY_IN_NAME = re.compile(r"_(\d{4})(\d{2})(\d{2})_v\d+_r\d+\.cdf$")


def _no_records(
    array: xr.DataArray, path: Path, inside: TimeRange, dataset: str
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
    folder, _stem, _display = daily_relative(dataset, label)
    return MissingUnit(TimeRange(start, stop), "no_records", f"{folder}/{path.name}")


__all__ = [
    "MAVEN_MAG_SCHEMA",
    "MAVEN_SWEA_SCHEMA",
    "MAVEN_SWIA_SCHEMA",
    "Maven",
    "MavenMag",
    "MavenSwea",
    "MavenSwia",
    "MavenVariable",
]
