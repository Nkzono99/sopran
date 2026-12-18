"""Wind SWE key parameters and MFI one-minute magnetic field from NASA SPDF."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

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
from sopran.core.schema import INTEGRATION_COORD, InstrumentSchema, VariableSchema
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
    from cdflib import CDF

    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/wind/"
_DOCS = public_doc_urls("data/wind/")
_LANGUAGES = ("ja", "en")
_XYZ = ("time", "component")
WindDataset = Literal["wi_k0_swe", "wi_h0_mfi", "wi_pm_3dp", "wi_elm2_3dp"]
_DIRECTORIES: dict[str, str] = {
    "wi_k0_swe": "swe/swe_k0",
    "wi_h0_mfi": "mfi/mfi_h0",
    "wi_pm_3dp": "3dp/3dp_pm",
    "wi_elm2_3dp": "3dp/3dp_elm2",
}
#: First day of each dataset in the SPDF archive (first file of the 1994 directory).
#: Datasets without an entry rely on the archive listing alone (``not_in_archive``).
_COVERAGE_START: dict[str, str] = {"wi_k0_swe": "1994-11-01", "wi_h0_mfi": "1994-11-13"}
#: ``Delta_time`` (half the collection interval, ms) above its VALIDMAX is a fill value.
_DELTA_TIME_VALIDMAX_MS = 300000.0

# SWE K0 master CDF (wi_k0_swe_00000000_v01.cdf): Epoch is "Time, centered" and
# Delta_time is "1/2 time interval to collect data for parameters" per record, so the
# collection interval varies and is carried in the ``integration_time`` coordinate.
# MFI H0 master CDF: Epoch is "Time, Centered ... (1 min)" for the 1-minute averages.
_DENSITY = VariableSchema(
    "proton_density",
    ("time",),
    "cm^-3",
    description="SWE proton density.",
    time_scale="UTC",
    time_reference="interval_center",
    quality="data_quality",
)
_VELOCITY = VariableSchema(
    "velocity",
    _XYZ,
    "km/s",
    frame="GSE",
    description="SWE solar wind velocity.",
    time_scale="UTC",
    time_reference="interval_center",
    quality="data_quality",
)
_THERMAL_SPEED = VariableSchema(
    "thermal_speed",
    ("time",),
    "km/s",
    description="SWE most probable proton thermal speed.",
    time_scale="UTC",
    time_reference="interval_center",
    quality="data_quality",
)
_FIELD = VariableSchema(
    "magnetic_field",
    _XYZ,
    "nT",
    frame="GSE",
    description="MFI one-minute mean magnetic field.",
    time_scale="UTC",
    time_reference="interval_center",
    integration_seconds=60.0,
)


# 3DP master CDFs (wi_pm_3dp, wi_elm2_3dp): Epoch is "Time, Centered"; the PM ion moments
# are computed on board at spin resolution and VALID is 1 for good data (0 bad); the ELM2
# electron moments come from EESA Low with VALID 1 for OK.
def _threedp(
    name: str, dims: tuple[str, ...], units: str, description: str, frame: str | None = None
) -> VariableSchema:
    return VariableSchema(
        name,
        dims,
        units,
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference="interval_center",
        quality="data_quality",
    )


_PM_VARIABLES = (
    ("proton_density", ("time",), "cm^-3", "3DP PESA Low proton density.", None, "P_DENS"),
    ("proton_velocity", _XYZ, "km/s", "3DP PESA Low proton velocity.", "GSE", "P_VELS"),
    ("proton_temperature", ("time",), "eV", "3DP PESA Low proton temperature.", None, "P_TEMP"),
    ("alpha_density", ("time",), "cm^-3", "3DP PESA Low alpha density.", None, "A_DENS"),
    ("alpha_velocity", _XYZ, "km/s", "3DP PESA Low alpha velocity.", "GSE", "A_VELS"),
    ("alpha_temperature", ("time",), "eV", "3DP PESA Low alpha temperature.", None, "A_TEMP"),
)
_ELM2_VARIABLES = (
    (
        "spacecraft_potential",
        ("time",),
        "V",
        "Spacecraft potential estimated from EESA Low electrons only.",
        None,
        "SC_POT",
    ),
    ("electron_density", ("time",), "cm^-3", "3DP EESA Low electron density.", None, "DENSITY"),
    ("electron_velocity", _XYZ, "km/s", "3DP EESA Low electron bulk velocity.", "GSE", "VELOCITY"),
    (
        "electron_temperature",
        ("time",),
        "eV",
        "3DP EESA Low average electron temperature.",
        None,
        "AVGTEMP",
    ),
    (
        "electron_thermal_speed",
        ("time",),
        "km/s",
        "3DP EESA Low electron most probable speed.",
        None,
        "VTHERMAL",
    ),
)
_PM_SCHEMAS = {item[0]: _threedp(*item[:5]) for item in _PM_VARIABLES}
_ELM2_SCHEMAS = {item[0]: _threedp(*item[:5]) for item in _ELM2_VARIABLES}

WIND_SWE_SCHEMA = InstrumentSchema("wind", "swe", (_DENSITY, _VELOCITY, _THERMAL_SPEED))
WIND_MFI_SCHEMA = InstrumentSchema("wind", "mfi", (_FIELD,))
WIND_PM_SCHEMA = InstrumentSchema("wind", "pm", tuple(_PM_SCHEMAS.values()))
WIND_ELM2_SCHEMA = InstrumentSchema("wind", "elm2", tuple(_ELM2_SCHEMAS.values()))

_GUIDE = {
    "ja": """# Wind SWE・MFI

Windの太陽風速度・陽子密度・熱速度（SWEのkey parameter、`WI_K0_SWE`）と1分平均の磁場
（MFI、`WI_H0_MFI`）を、NASA SPDFの日別CDFから観測時刻のまま読みます。

- `swe.proton_density`、`swe.velocity`（GSE）、`swe.thermal_speed`：`data_quality`座標は
  `QF_Np`・`QF_V`・`QF_Vth`（0が良好、2と130は要注意）。時刻は収集区間の中心で、
  区間の長さは`integration_time`座標（秒、配布元の`Delta_time`の2倍）です。
- `mfi.magnetic_field`：1分平均（GSE、nT）。時刻は1分区間の中心です。
- `pm.proton_density`、`proton_velocity`、`proton_temperature`、`alpha_*`：3DP PESA Lowの
  スピン分解能のイオンモーメント（`WI_PM_3DP`、温度はeV）。
- `elm2.spacecraft_potential`、`electron_density`、`electron_velocity`、`electron_temperature`、
  `electron_thermal_speed`：3DP EESA Lowの電子モーメントと衛星電位（`WI_ELM2_3DP`）。
  3DPの`data_quality`座標は`VALID`で、**1が良好**（SWEとは逆）です。

`plan()`で読むファイルとStoreでの状態を確認でき、`load(missing="warn")`で無い日と
その理由（未取得・配布元に無い・観測期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# Wind SWE and MFI

SOPRAN reads the Wind solar wind velocity, proton density and thermal speed (SWE key
parameters, `WI_K0_SWE`) and the one-minute magnetic field (MFI, `WI_H0_MFI`) from the daily
NASA SPDF CDF files at the spacecraft observation times.

- `swe.proton_density`, `swe.velocity` (GSE), `swe.thermal_speed`: the `data_quality`
  coordinate holds `QF_Np`, `QF_V` and `QF_Vth` (0 is good; 2 and 130 call for caution).
  Times mark the center of the collection interval, whose length is the `integration_time`
  coordinate (seconds, twice the provider's `Delta_time`).
- `mfi.magnetic_field`: one-minute means (GSE, nT) time-tagged at the center of the minute.
- `pm.proton_density`, `proton_velocity`, `proton_temperature`, `alpha_*`: 3DP PESA Low ion
  moments at spin resolution (`WI_PM_3DP`, temperatures in eV).
- `elm2.spacecraft_potential`, `electron_density`, `electron_velocity`,
  `electron_temperature`, `electron_thermal_speed`: 3DP EESA Low electron moments and the
  spacecraft potential (`WI_ELM2_3DP`). For 3DP the `data_quality` coordinate is `VALID`,
  where **1 is good** (the opposite of SWE).

`plan()` lists the files a load reads and their state in the Store; `load(missing="warn")`
reports days without data and why (not downloaded, not in the archive, outside the coverage,
no records).

See the public documentation for details: {url}
""",
}


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"Wind guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.wind",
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
        source="sopran.missions.wind.examples",
    )


@dataclass(frozen=True)
class WindVariable:
    """One Wind variable read from the daily SPDF CDF files."""

    mission: Wind
    instrument: str
    schema_definition: VariableSchema
    dataset: WindDataset
    cdf_name: str
    quality_name: str | None = None

    @property
    def name(self) -> str:
        return self.schema_definition.name

    @property
    def dataset_id(self) -> str:
        return f"wind.{self.instrument}.{self.name}"

    @property
    def _directory(self) -> str:
        return _DIRECTORIES[self.dataset]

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
                f"coverage: {_coverage_label(self.dataset)}",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        instrument: _WindInstrument = getattr(self.mission, self.instrument)
        return instrument.guide(language=language)

    def example(self) -> GuidePage:
        return _example_page(
            f"Wind {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2009-03-09T00:00", "2009-03-09T06:00"))
endpoint = view.wind.{self.instrument}.{self.name}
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
        files = self.mission.files
        planned = [_unavailable(files, self._directory, self.dataset, unit) for unit in outside]
        if inside is not None:
            planned.extend(daily_cdf_plan(files, self._directory, self.dataset, inside))
        years = sorted({label[:4] for label in (inside.days() if inside is not None else ())})
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"provider_dataset": self.dataset.upper(), "variable": self.cdf_name},
            download=self.mission._policy(download),
            remote_directories=tuple(f"{_BASE}{self._directory}/{year}/" for year in years),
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
            found, absent = daily_cdf_paths(
                self.mission.files, self._directory, self.dataset, inside, policy
            )
            units.extend(absent)
            for path in found:
                array = self._read(path)
                arrays.append(array)
                paths.append(path)
                unit = _no_records(array, path, inside, self._directory)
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
            time_reference="interval_center",
        )
        if schema.frame is not None:
            data.attrs["frame"] = schema.frame
        availability = Availability(selected, tuple(units))
        availability.report(missing, label=f"{self.dataset_id} ({self.dataset.upper()})")
        return SopranArray(
            schema.name, selected, schema, tuple(paths), xr=data, availability=availability
        )

    def _array(self, values: np.ndarray, times: np.ndarray) -> xr.DataArray:
        import xarray as xr

        if self.schema().dims == _XYZ:
            return xr.DataArray(
                values.reshape(-1, 3),
                dims=_XYZ,
                coords={"time": times, "component": ["x", "y", "z"]},
            )
        return xr.DataArray(values.reshape(-1), dims=("time",), coords={"time": times})

    def _empty(self) -> xr.DataArray:
        empty = np.empty(0)
        data = self._array(
            np.empty((0, 3) if self.schema().dims == _XYZ else 0),
            np.empty(0, dtype="datetime64[ns]"),
        )
        if self.quality_name is not None:
            data = data.assign_coords(data_quality=("time", empty))
        if self.dataset == "wi_k0_swe":
            data = data.assign_coords({INTEGRATION_COORD: ("time", empty, {"units": "s"})})
        if self.dataset == "wi_h0_mfi":
            data = data.assign_coords(
                sample_count=("time", empty),
                instrument_mode=("time", empty),
                rms_gse=(_XYZ, np.empty((0, 3)), {"units": "nT"}),
            )
        return data

    def _read(self, path: Path) -> xr.DataArray:
        cdf = open_cdf(path, extra="wind")
        epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
        if not isinstance(epoch, str):
            raise DecodeError(f"{self.cdf_name} in {path} has no CDF epoch dependency")
        times = cdf_epoch(cdf, epoch)
        values = cdf_values(cdf, self.cdf_name, rows=times.size)
        data = self._array(values, times)
        if self.quality_name is not None:
            flags = cdf_values(cdf, self.quality_name, rows=times.size)
            data = data.assign_coords(
                data_quality=("time", flags, {"source_variable": self.quality_name})
            )
        if self.dataset == "wi_k0_swe":
            data = data.assign_coords(
                {
                    INTEGRATION_COORD: (
                        "time",
                        _collection_seconds(cdf, times.size),
                        {"units": "s", "source_variable": "2 * Delta_time"},
                    )
                }
            )
        if self.dataset == "wi_h0_mfi":
            data = data.assign_coords(
                sample_count=("time", cdf_values(cdf, "NUM_PTS", rows=times.size)),
                instrument_mode=("time", cdf_values(cdf, "MAG_MODE", rows=times.size)),
                rms_gse=(
                    _XYZ,
                    cdf_values(cdf, "BRMSGSE", rows=times.size).reshape(-1, 3),
                    {"units": "nT"},
                ),
            )
        return data


def _collection_seconds(cdf: CDF, rows: int) -> np.ndarray:
    """Per-record collection interval in seconds (NaN where the file has none)."""

    info = cdf.cdf_info()
    if "Delta_time" not in (*info.zVariables, *info.rVariables):
        return np.full(rows, np.nan)
    half_ms = cdf_values(cdf, "Delta_time", rows=rows)
    half_ms[~((half_ms >= 0.0) & (half_ms <= _DELTA_TIME_VALIDMAX_MS))] = np.nan
    return np.asarray(2.0 * half_ms / 1000.0)


class _WindInstrument:
    name: str
    title: str
    schema_definition: InstrumentSchema

    def __init__(self, mission: Wind) -> None:
        self.mission = mission

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"Wind.{self.name.upper()}",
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
            f"Wind {self.name.upper()} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2009-03-09T00:00", "2009-03-09T06:00"))
data = view.wind.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, WindVariable]:
        return {
            variable.name: getattr(self, variable.name)
            for variable in self.schema_definition.variables
        }


class WindSwe(_WindInstrument):
    name = "swe"
    title = "Wind SWE"
    schema_definition = WIND_SWE_SCHEMA

    def __init__(self, mission: Wind) -> None:
        super().__init__(mission)
        self.proton_density = WindVariable(mission, "swe", _DENSITY, "wi_k0_swe", "Np", "QF_Np")
        self.velocity = WindVariable(mission, "swe", _VELOCITY, "wi_k0_swe", "V_GSE", "QF_V")
        self.thermal_speed = WindVariable(
            mission, "swe", _THERMAL_SPEED, "wi_k0_swe", "THERMAL_SPD", "QF_Vth"
        )


class WindMfi(_WindInstrument):
    name = "mfi"
    title = "Wind MFI"
    schema_definition = WIND_MFI_SCHEMA

    def __init__(self, mission: Wind) -> None:
        super().__init__(mission)
        self.magnetic_field = WindVariable(mission, "mfi", _FIELD, "wi_h0_mfi", "BGSE")


class WindPm(_WindInstrument):
    """3DP PESA Low proton and alpha moments computed on board (``WI_PM_3DP``)."""

    name = "pm"
    title = "Wind 3DP PM"
    schema_definition = WIND_PM_SCHEMA

    def __init__(self, mission: Wind) -> None:
        super().__init__(mission)
        for name, *_rest, cdf_name in _PM_VARIABLES:
            variable = WindVariable(
                mission, "pm", _PM_SCHEMAS[name], "wi_pm_3dp", cdf_name, "VALID"
            )
            setattr(self, name, variable)

    proton_density: WindVariable
    proton_velocity: WindVariable
    proton_temperature: WindVariable
    alpha_density: WindVariable
    alpha_velocity: WindVariable
    alpha_temperature: WindVariable


class WindElm2(_WindInstrument):
    """3DP EESA Low electron moments and spacecraft potential (``WI_ELM2_3DP``)."""

    name = "elm2"
    title = "Wind 3DP ELM2"
    schema_definition = WIND_ELM2_SCHEMA

    def __init__(self, mission: Wind) -> None:
        super().__init__(mission)
        for name, *_rest, cdf_name in _ELM2_VARIABLES:
            variable = WindVariable(
                mission, "elm2", _ELM2_SCHEMAS[name], "wi_elm2_3dp", cdf_name, "VALID"
            )
            setattr(self, name, variable)

    spacecraft_potential: WindVariable
    electron_density: WindVariable
    electron_velocity: WindVariable
    electron_temperature: WindVariable
    electron_thermal_speed: WindVariable


class Wind:
    """SWE plasma and MFI field on the spacecraft's original observation times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "wind", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.swe = WindSwe(self)
        self.mfi = WindMfi(self)
        self.pm = WindPm(self)
        self.elm2 = WindElm2(self)

    @classmethod
    def from_view(cls, view: View) -> Wind:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def info(self) -> InfoPage:
        return InfoPage(
            title="Wind",
            lines=(
                "swe: SWE key-parameter proton moments (WI_K0_SWE)",
                "mfi: MFI one-minute magnetic field (WI_H0_MFI)",
                "pm: 3DP PESA Low proton and alpha moments (WI_PM_3DP)",
                "elm2: 3DP EESA Low electron moments and spacecraft potential (WI_ELM2_3DP)",
                "source: NASA SPDF daily CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("Wind", language)

    def example(self) -> GuidePage:
        return _example_page(
            "Wind Example",
            """
import sopran as spn

view = spn.view(time=spn.period("2009-03-09T00:00", "2009-03-09T00:15"))
velocity = view.wind.swe.velocity.load()
field = view.wind.mfi.magnetic_field.load()
velocity.to_xarray().data_quality
field.plot()
""",
        )

    def endpoints(self) -> dict[str, WindVariable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in (self.swe, self.mfi, self.pm, self.elm2)
            for name, endpoint in instrument.variables().items()
        }

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2009-03-09", "2009-03-10")), '
                "or use spn.view(time=...).wind"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


def _coverage(
    selected: TimeRange, dataset: str
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the dataset's coverage and the days before it."""

    first = _COVERAGE_START.get(dataset)
    if first is None:
        return selected, ()
    start = day(first).start
    outside = tuple(
        MissingUnit(day(label), "outside_coverage", detail=f"{dataset.upper()} starts {first}")
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


def _coverage_label(dataset: str) -> str:
    first = _COVERAGE_START.get(dataset)
    return f"from {first}" if first is not None else "see plan()"


def _unavailable(
    files: ArchiveFiles, directory: str, dataset: str, unit: MissingUnit
) -> PlannedFile:
    assert unit.time is not None
    label = unit.time.start.date().isoformat()
    folder, _stem, display = daily_cdf_relative(directory, dataset, label)
    relative = f"{folder}/{display}"
    return PlannedFile(
        provider_path=relative,
        status="unavailable",
        raw_path=files.raw_relative(relative),
        time=unit.time,
        note=unit.detail,
    )


_DAY_IN_NAME = re.compile(r"_(\d{4})(\d{2})(\d{2})_v\d+\.cdf$")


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
    return MissingUnit(TimeRange(start, stop), "no_records", f"{directory}/{label[:4]}/{path.name}")


__all__ = [
    "WIND_ELM2_SCHEMA",
    "WIND_MFI_SCHEMA",
    "WIND_PM_SCHEMA",
    "WIND_SWE_SCHEMA",
    "Wind",
    "WindElm2",
    "WindMfi",
    "WindPm",
    "WindSwe",
    "WindVariable",
]
