"""Parker Solar Probe FIELDS MAG and SWEAP SPC and SPAN-i data from NASA SPDF."""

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

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/psp/"
_DOCS = public_doc_urls("data/psp/")
_LANGUAGES = ("ja", "en")
_XYZ = ("time", "component")
_SPECTRUM = ("time", "energy_bin")
PspDataset = Literal["psp_fld_l2_mag_rtn_1min", "psp_swp_spc_l3i", "psp_swp_spi_sf00_l3_mom"]
#: SPDF directory of each dataset; files sit in ``<directory>/<YYYY>/``.
_DIRECTORIES: dict[str, str] = {
    "psp_fld_l2_mag_rtn_1min": "fields/l2/mag_rtn_1min",
    "psp_swp_spc_l3i": "sweap/spc/l3/l3i",
    "psp_swp_spi_sf00_l3_mom": "sweap/spi/l3/spi_sf00_l3_mom",
}
#: First day of each dataset, from the NASA SPASE records of the SPDF datasets.
_COVERAGE_START: dict[str, str] = {
    "psp_fld_l2_mag_rtn_1min": "2018-10-06",
    "psp_swp_spc_l3i": "2018-10-06",
    "psp_swp_spi_sf00_l3_mom": "2018-10-02",
}
#: Per-record energy table of each spectrum dataset.
_ENERGY_TABLES: dict[str, str] = {"psp_swp_spi_sf00_l3_mom": "ENERGY_VALS"}

# Master CDFs: the MAG 1-minute epoch and the SPC epoch do not say where in the sample
# the time stamp lies, so no reference is declared for them. SPAN-i epoch is "Time at
# middle of sample"; its cadence depends on the instrument mode (SPASE: typically 3.5 s,
# 7 s or 224 s), so no fixed integration interval is declared.
_UTC: dict[str, Any] = {"time_scale": "UTC"}
_SPI_TIME: dict[str, Any] = {"time_scale": "UTC", "time_reference": "interval_center"}

_FIELD = VariableSchema(
    "magnetic_field",
    _XYZ,
    "nT",
    frame="RTN",
    description="FIELDS fluxgate magnetic field, 1-minute cadence, in RTN coordinates.",
    **_UTC,
)
_SPC_DENSITY = VariableSchema(
    "proton_density",
    ("time",),
    "cm^-3",
    description="SPC proton density from Maxwellian fits (all qualities).",
    quality="data_quality",
    **_UTC,
)
_SPC_VELOCITY = VariableSchema(
    "proton_velocity",
    _XYZ,
    "km/s",
    frame="RTN",
    description="SPC proton bulk velocity from Maxwellian fits in the inertial RTN frame.",
    quality="data_quality",
    **_UTC,
)
_SPC_THERMAL_SPEED = VariableSchema(
    "proton_thermal_speed",
    ("time",),
    "km/s",
    description="SPC proton radial most probable thermal speed from Maxwellian fits.",
    quality="data_quality",
    **_UTC,
)
_SPC_POSITION = VariableSchema(
    "position",
    _XYZ,
    "km",
    frame="HCI",
    description="Spacecraft position from the Sun in heliocentric inertial (HCI) coordinates.",
    **_UTC,
)
_SPI_DENSITY = VariableSchema(
    "ion_density",
    ("time",),
    "cm^-3",
    description="SPAN-i partial-moment proton density (part of the distribution is outside "
    "the field of view).",
    quality="data_quality",
    **_SPI_TIME,
)
_SPI_VELOCITY = VariableSchema(
    "ion_velocity",
    _XYZ,
    "km/s",
    frame="RTN",
    description="SPAN-i partial-moment proton velocity in RTN, spacecraft velocity removed.",
    quality="data_quality",
    **_SPI_TIME,
)
_SPI_TEMPERATURE = VariableSchema(
    "ion_temperature",
    ("time",),
    "eV",
    description="SPAN-i partial-moment temperature (mean of the tensor trace).",
    quality="data_quality",
    **_SPI_TIME,
)
_SPI_ENERGY_FLUX = VariableSchema(
    "ion_energy_flux",
    _SPECTRUM,
    "eV/(cm^2 s sr eV)",
    description=(
        "SPAN-i differential energy flux versus energy; the energy table is the "
        "(time, energy_bin) coordinate 'energy' in eV."
    ),
    log_scale=True,
    log_dims=("energy",),
    quality="data_quality",
    **_SPI_TIME,
)
PSP_FIELDS_SCHEMA = InstrumentSchema("psp", "fields", (_FIELD,))
PSP_SPC_SCHEMA = InstrumentSchema(
    "psp", "spc", (_SPC_DENSITY, _SPC_VELOCITY, _SPC_THERMAL_SPEED, _SPC_POSITION)
)
PSP_SPI_SCHEMA = InstrumentSchema(
    "psp", "spi", (_SPI_DENSITY, _SPI_VELOCITY, _SPI_TEMPERATURE, _SPI_ENERGY_FLUX)
)

_GUIDE = {
    "ja": """# Parker Solar Probe FIELDS・SWEAP

Parker Solar Probe（PSP）の磁場（FIELDS MAG）と太陽風イオン（SWEAPのSPCとSPAN-i）を、
NASA SPDFの日別CDFから観測時刻のまま読みます。
太陽近傍の太陽風とその乱流・構造を見るためのデータです。

- `fields.magnetic_field`：1分値の磁場（nT、RTN）。
- `spc.proton_density`、`spc.proton_velocity`（RTN）、`spc.proton_thermal_speed`：
  SPC（Solar Probe Cup）のマクスウェル分布のfit値。
  `data_quality`座標は`general_flag`（0が良好、正が不良、-1が未判定）。
- `spc.position`：太陽中心の探査機位置（km、HCI）。
- `spi.ion_density`、`spi.ion_velocity`（RTN）、`spi.ion_temperature`、`spi.ion_energy_flux`：
  SPAN-iの部分モーメント。分布の一部は視野の外にあるため、値は過小になり得ます。
  `data_quality`座標は`QUALITY_FLAG`（ビットごとの意味を持つ整数）。時刻は積算の中心です。

`plan()`で読むファイルとStoreでの状態を確認でき、`load(missing="warn")`で無い日と
その理由（未取得・配布元に無い・観測期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# Parker Solar Probe FIELDS and SWEAP

SOPRAN reads the Parker Solar Probe (PSP) magnetic field (FIELDS MAG) and solar wind ions
(SWEAP SPC and SPAN-i) from the daily NASA SPDF CDF files at the spacecraft observation times,
for studies of the near-Sun solar wind and its structure and turbulence.

- `fields.magnetic_field`: 1-minute magnetic field (nT, RTN).
- `spc.proton_density`, `spc.proton_velocity` (RTN), `spc.proton_thermal_speed`: Solar Probe
  Cup Maxwellian fits. The `data_quality` coordinate holds `general_flag` (0 good, positive
  bad, -1 not determined).
- `spc.position`: spacecraft position from the Sun (km, HCI).
- `spi.ion_density`, `spi.ion_velocity` (RTN), `spi.ion_temperature`, `spi.ion_energy_flux`:
  SPAN-i partial moments. Part of the distribution lies outside the field of view, so the
  moments can be underestimates. The `data_quality` coordinate holds the bitwise
  `QUALITY_FLAG`. Times mark the sample center.

`plan()` lists the files a load reads and their state in the Store; `load(missing="warn")`
reports days without data and why (not downloaded, not in the archive, outside the coverage,
no records).

See the public documentation for details: {url}
""",
}


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"PSP guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.psp",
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
        source="sopran.missions.psp.examples",
    )


@dataclass(frozen=True)
class PspVariable:
    """One Parker Solar Probe variable read from the daily SPDF CDF files."""

    mission: Psp
    instrument: str
    schema_definition: VariableSchema
    dataset: PspDataset
    cdf_name: str
    quality_name: str | None = None

    @property
    def name(self) -> str:
        return self.schema_definition.name

    @property
    def dataset_id(self) -> str:
        return f"psp.{self.instrument}.{self.name}"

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
                f"coverage: from {_COVERAGE_START[self.dataset]}",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return cast("_PspInstrument", getattr(self.mission, self.instrument)).guide(
            language=language
        )

    def example(self) -> GuidePage:
        if self.schema_definition.dims == _SPECTRUM:
            plot = 'data.spectrogram(y="energy").show()'
        else:
            plot = "data.plot()"
        return _example_page(
            f"PSP {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2021-04-29T00:00", "2021-04-29T06:00"))
endpoint = view.psp.{self.instrument}.{self.name}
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
        )
        if schema.time_reference is not None:
            data.attrs["time_reference"] = schema.time_reference
        if schema.frame is not None:
            data.attrs["frame"] = schema.frame
        if self.name == "position":
            data.attrs["origin"] = "SUN"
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
        cdf = open_cdf(path, extra="psp")
        epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
        if not isinstance(epoch, str):
            raise DecodeError(f"{self.cdf_name} in {path} has no CDF epoch dependency")
        times = cdf_epoch(cdf, epoch)
        values = cdf_values(cdf, self.cdf_name, rows=times.size)
        energy = None
        if self.dataset in _ENERGY_TABLES and self.schema().dims == _SPECTRUM:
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
    if raw.shape == shape:
        return raw
    if raw.size == shape[1]:
        return np.broadcast_to(raw.reshape(1, -1), shape).copy()
    raise DecodeError(f"{name} in {path} has shape {raw.shape}; expected {shape}")


class _PspInstrument:
    name: str
    title: str
    schema_definition: InstrumentSchema

    def __init__(self, mission: Psp) -> None:
        self.mission = mission

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"PSP.{self.name.upper()}",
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
            f"PSP {self.name.upper()} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2021-04-29T00:00", "2021-04-29T06:00"))
data = view.psp.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, PspVariable]:
        return {
            variable.name: getattr(self, variable.name)
            for variable in self.schema_definition.variables
        }


class PspFields(_PspInstrument):
    name = "fields"
    title = "PSP FIELDS"
    schema_definition = PSP_FIELDS_SCHEMA

    def __init__(self, mission: Psp) -> None:
        super().__init__(mission)
        self.magnetic_field = PspVariable(
            mission, "fields", _FIELD, "psp_fld_l2_mag_rtn_1min", "psp_fld_l2_mag_RTN_1min"
        )


class PspSpc(_PspInstrument):
    name = "spc"
    title = "PSP SWEAP SPC"
    schema_definition = PSP_SPC_SCHEMA

    def __init__(self, mission: Psp) -> None:
        super().__init__(mission)
        dataset: PspDataset = "psp_swp_spc_l3i"
        flag = "general_flag"
        self.proton_density = PspVariable(mission, "spc", _SPC_DENSITY, dataset, "np_fit", flag)
        self.proton_velocity = PspVariable(
            mission, "spc", _SPC_VELOCITY, dataset, "vp_fit_RTN", flag
        )
        self.proton_thermal_speed = PspVariable(
            mission, "spc", _SPC_THERMAL_SPEED, dataset, "wp_fit", flag
        )
        self.position = PspVariable(mission, "spc", _SPC_POSITION, dataset, "sc_pos_HCI")


class PspSpi(_PspInstrument):
    name = "spi"
    title = "PSP SWEAP SPAN-i"
    schema_definition = PSP_SPI_SCHEMA

    def __init__(self, mission: Psp) -> None:
        super().__init__(mission)
        dataset: PspDataset = "psp_swp_spi_sf00_l3_mom"
        flag = "QUALITY_FLAG"
        self.ion_density = PspVariable(mission, "spi", _SPI_DENSITY, dataset, "DENS", flag)
        self.ion_velocity = PspVariable(
            mission, "spi", _SPI_VELOCITY, dataset, "VEL_RTN_SUN", flag
        )
        self.ion_temperature = PspVariable(mission, "spi", _SPI_TEMPERATURE, dataset, "TEMP", flag)
        self.ion_energy_flux = PspVariable(
            mission, "spi", _SPI_ENERGY_FLUX, dataset, "EFLUX_VS_ENERGY", flag
        )


class Psp:
    """FIELDS magnetic field and SWEAP ions on the spacecraft's original times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "psp", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.fields = PspFields(self)
        self.spc = PspSpc(self)
        self.spi = PspSpi(self)

    @classmethod
    def from_view(cls, view: View) -> Psp:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def info(self) -> InfoPage:
        return InfoPage(
            title="Parker Solar Probe",
            lines=(
                "fields: FIELDS MAG 1-minute magnetic field in RTN (PSP_FLD_L2_MAG_RTN_1MIN)",
                "spc: SWEAP SPC proton fits and HCI position (PSP_SWP_SPC_L3I)",
                "spi: SWEAP SPAN-i partial moments and spectra (PSP_SWP_SPI_SF00_L3_MOM)",
                "source: NASA SPDF daily CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("Parker Solar Probe", language)

    def example(self) -> GuidePage:
        return _example_page(
            "PSP Example",
            """
import sopran as spn

view = spn.view(time=spn.period("2021-04-29T00:00", "2021-04-29T06:00"))
field = view.psp.fields.magnetic_field.load()
velocity = view.psp.spc.proton_velocity.load()
ions = view.psp.spi.ion_energy_flux.load()
velocity.to_xarray().data_quality
ions.spectrogram(y="energy").show()
""",
        )

    def endpoints(self) -> dict[str, PspVariable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in (self.fields, self.spc, self.spi)
            for name, endpoint in instrument.variables().items()
        }

    def positions(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> Positions:
        """Spacecraft positions from the Sun (HCI, km) taken from the SPC files."""

        array = self.spc.position.load(time, download=download, missing=missing)
        return Positions.from_array(array, name="psp", definition="spacecraft", origin="SUN")

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2021-04-29", "2021-04-30")), '
                "or use spn.view(time=...).psp"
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
        MissingUnit(day(label), "outside_coverage", detail=f"{dataset.upper()} starts {first}")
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
    "PSP_FIELDS_SCHEMA",
    "PSP_SPC_SCHEMA",
    "PSP_SPI_SCHEMA",
    "Psp",
    "PspFields",
    "PspSpc",
    "PspSpi",
    "PspVariable",
]
