"""THEMIS-A, D and E (Earth-orbiting THEMIS probes): FGM, ESA and state endpoints."""

from __future__ import annotations

import re
from collections.abc import Callable
from difflib import get_close_matches
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from sopran.core.availability import (
    Availability,
    MissingMode,
    MissingUnit,
    validate_missing_mode,
)
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.positions import Positions
from sopran.core.schema import INTEGRATION_COORD, InstrumentSchema, VariableSchema
from sopran.core.spdf import (
    daily_cdf_paths,
    daily_cdf_plan,
    daily_cdf_relative,
    select_cdf_interval,
)
from sopran.core.store import Store
from sopran.core.time import TimeRange, day

from .cdaweb import (
    LAUNCH_DATE,
    PROBE_IDS,
    EsaMode,
    read_esa_variable,
    read_fgm_field,
    read_state_position,
    themis_dataset,
    themis_directory,
    themis_files,
    themis_remote_dir,
)

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.plotting import PlotItem
    from sopran.core.view import View

_GUIDE_LANGUAGES = ("ja", "en")
_PUBLIC_DOC_URLS = public_doc_urls("data/themis/")
_EXTRA = "themis"

# Time fields from the SPDF master CDFs (tha_l2_fgm, tha_l2_esa, tha_l1_state; thd and
# the are the same): all times are UTC seconds since 1970 ("unleaped seconds"). FGS is
# the on-board spin fit ("spin-resolution/~3 sec"); the files do not say where in the
# spin the time tag lies, so no time_reference is declared. ESA times "mark center
# time of data sample" and <prefix>_delta_time gives each sample's duration, carried
# as the integration_time coordinate. State positions are instantaneous ephemeris
# values; the state files give no units on <probe>_pos_gse/_gsm, while the matching
# orbit-plot variables (<probe>_pos_gseV/_gsmV) say km.
_UTC = "UTC"
_ESA_TIME: dict[str, Any] = {"time_scale": _UTC, "time_reference": "interval_center"}

THEMIS_MAGNETIC_FIELD = VariableSchema(
    name="magnetic_field",
    aliases=("b", "fgm"),
    dims=("time", "component"),
    units="nT",
    frame="GSE",
    description="FGM spin-resolution (~3 s, FGS) magnetic field vector in GSE (all qualities).",
    time_scale=_UTC,
    integration_seconds=3.0,
)
THEMIS_MAGNETIC_FIELD_GSM = VariableSchema(
    name="magnetic_field_gsm",
    aliases=("b_gsm",),
    dims=("time", "component"),
    units="nT",
    frame="GSM",
    description="FGM spin-resolution (~3 s, FGS) magnetic field vector in GSM (all qualities).",
    time_scale=_UTC,
    integration_seconds=3.0,
)
THEMIS_FGM_SCHEMA = InstrumentSchema(
    mission="themis",
    instrument="fgm",
    variables=(THEMIS_MAGNETIC_FIELD, THEMIS_MAGNETIC_FIELD_GSM),
)
THEMIS_POSITION = VariableSchema(
    name="position",
    aliases=("pos",),
    dims=("time", "component"),
    units="km",
    frame="GSE",
    description="THEMIS state position relative to the Earth centre in GSE coordinates.",
    time_scale=_UTC,
    time_reference="instant",
)
THEMIS_POSITION_GSM = VariableSchema(
    name="position_gsm",
    aliases=("pos_gsm",),
    dims=("time", "component"),
    units="km",
    frame="GSM",
    description="THEMIS state position relative to the Earth centre in GSM coordinates.",
    time_scale=_UTC,
    time_reference="instant",
)
THEMIS_STATE_SCHEMA = InstrumentSchema(
    mission="themis", instrument="state", variables=(THEMIS_POSITION, THEMIS_POSITION_GSM)
)
THEMIS_ION_ENERGY_FLUX = VariableSchema(
    name="ion_energy_flux",
    aliases=("ion_eflux", "esa"),
    dims=("time", "energy_bin"),
    units="eV/(cm^2 s sr eV)",
    description=(
        "ESA ion differential energy flux; the energy table is the per-record "
        "(time, energy_bin) coordinate 'energy' in eV."
    ),
    log_scale=True,
    log_dims=("energy",),
    **_ESA_TIME,
)
THEMIS_ELECTRON_ENERGY_FLUX = VariableSchema(
    name="electron_energy_flux",
    aliases=("electron_eflux",),
    dims=("time", "energy_bin"),
    units="eV/(cm^2 s sr eV)",
    description=(
        "ESA electron differential energy flux; the energy table is the per-record "
        "(time, energy_bin) coordinate 'energy' in eV."
    ),
    log_scale=True,
    log_dims=("energy",),
    **_ESA_TIME,
)
THEMIS_ION_DENSITY = VariableSchema(
    name="ion_density",
    dims=("time",),
    units="cm^-3",
    description="ESA ground-processed ion density moment.",
    quality="data_quality",
    **_ESA_TIME,
)
THEMIS_ION_VELOCITY = VariableSchema(
    name="ion_velocity",
    aliases=("ion_bulk_velocity",),
    dims=("time", "component"),
    units="km/s",
    frame="GSE",
    description="ESA ground-processed ion bulk velocity moment in GSE.",
    quality="data_quality",
    **_ESA_TIME,
)
THEMIS_ELECTRON_DENSITY = VariableSchema(
    name="electron_density",
    dims=("time",),
    units="cm^-3",
    description="ESA ground-processed electron density moment.",
    quality="data_quality",
    **_ESA_TIME,
)
THEMIS_ION_QUALITY = VariableSchema(
    name="ion_data_quality",
    dims=("time",),
    units="1",
    description="Native ESA ion moment quality flags (0 is good; missing flags are NaN).",
    **_ESA_TIME,
)
THEMIS_ELECTRON_QUALITY = VariableSchema(
    name="electron_data_quality",
    dims=("time",),
    units="1",
    description="Native ESA electron moment quality flags (0 is good; missing flags are NaN).",
    **_ESA_TIME,
)
THEMIS_ESA_SCHEMA = InstrumentSchema(
    mission="themis",
    instrument="esa",
    variables=(
        THEMIS_ION_ENERGY_FLUX,
        THEMIS_ELECTRON_ENERGY_FLUX,
        THEMIS_ION_DENSITY,
        THEMIS_ION_VELOCITY,
        THEMIS_ELECTRON_DENSITY,
        THEMIS_ION_QUALITY,
        THEMIS_ELECTRON_QUALITY,
    ),
)

# variable name -> (species, CDF quantity)
_ESA_QUANTITIES: dict[str, tuple[Literal["i", "e"], Any]] = {
    "ion_energy_flux": ("i", "en_eflux"),
    "electron_energy_flux": ("e", "en_eflux"),
    "ion_density": ("i", "density"),
    "ion_velocity": ("i", "velocity_gse"),
    "electron_density": ("e", "density"),
    "ion_data_quality": ("i", "data_quality"),
    "electron_data_quality": ("e", "data_quality"),
}


class Themis:
    """Object-oriented entry point for the Earth-orbiting THEMIS probes A, D and E.

    THEMIS-B and C fly around the Moon as ARTEMIS and are read with ``spn.artemis``.
    """

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        view: View | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        self.store = store or Store()
        self.download = resolve_download_mode(download)
        self.view = view
        self.files = themis_files(self.store, timeout_seconds=timeout_seconds)
        self.a: ThemisProbe = ThemisProbe(self, "a")
        self.d: ThemisProbe = ThemisProbe(self, "d")
        self.e: ThemisProbe = ThemisProbe(self, "e")

    @classmethod
    def from_view(cls, view: View) -> Themis:
        """Build a mission whose endpoints default to the view's time, Store and policy."""

        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            view=view,
        )

    def probes(self) -> tuple[ThemisProbe, ...]:
        return (self.a, self.d, self.e)

    def info(self) -> InfoPage:
        return InfoPage(
            title="THEMIS",
            lines=(
                "a: THEMIS-A (tha)",
                "d: THEMIS-D (thd)",
                "e: THEMIS-E (the)",
                "THEMIS-B and C are ARTEMIS P1 and P2: use spn.artemis",
                "source: NASA SPDF/CDAWeb THEMIS instrument and state CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _read_guide(title="THEMIS", language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        return _example_page(
            "THEMIS Example",
            """# THEMIS Example

```python
import sopran as spn

th = spn.themis
time = spn.day("2008-02-26")

stack = spn.stack(
    th.a.esa.ion_energy_flux.spectrogram(time),
    th.a.fgm.magnetic_field.lines(time, components="xyz"),
)
plot_result = stack.plot()
fig = plot_result.fig
```
""",
        )

    def endpoints(self) -> dict[str, ThemisVariableEndpoint]:
        """Every loadable variable, keyed by its attribute path (``"a.fgm.magnetic_field"``)."""

        return {
            f"{probe.probe}.{instrument.instrument_id}.{variable.name}": getattr(
                instrument, variable.name
            )
            for probe in self.probes()
            for instrument in probe.instruments()
            for variable in instrument.schema_definition.variables
        }


class ThemisProbe:
    def __init__(self, mission: Themis, probe: str) -> None:
        self.mission = mission
        self.probe = probe
        self.probe_id = PROBE_IDS[probe]
        self.fgm: ThemisFgmInstrument = ThemisFgmInstrument(self)
        self.esa: ThemisEsaInstrument = ThemisEsaInstrument(self)
        self.state: ThemisStateInstrument = ThemisStateInstrument(self)

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"THEMIS.{self.probe.upper()}",
            lines=(
                f"spacecraft: THEMIS-{self.probe.upper()} ({self.probe_id})",
                "fgm: fluxgate magnetometer",
                "esa: electrostatic analyzer",
                "state: spacecraft position in Earth-centred GSE and GSM",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        return self.mission.example()

    def instruments(self) -> tuple[_ThemisInstrument, ...]:
        return (self.fgm, self.esa, self.state)

    def schema(self) -> InstrumentSchema:
        """Every variable of the probe's FGM, ESA and state products."""

        return InstrumentSchema(
            mission="themis",
            instrument=self.probe,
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
        """Spacecraft positions (geocentric GSE, km) for cross-mission matching.

        Built from ``state.position``; days without a state file give no rows and
        are listed by ``state.position.load(...).availability``.
        """

        array = self.state.position.load(time, download=download, missing=missing)
        return Positions.from_array(
            array, name=f"themis.{self.probe}", definition="spacecraft", origin="EARTH"
        )


class _ThemisInstrument:
    instrument_id: str
    schema_definition: InstrumentSchema

    def __init__(self, probe: ThemisProbe) -> None:
        self.probe = probe

    @property
    def dataset_prefix(self) -> str:
        return f"themis.{self.probe.probe}.{self.instrument_id}"

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"THEMIS.{self.probe.probe.upper()}.{self.instrument_id.upper()}",
            lines=tuple(
                f"{variable.name}: {variable.description}"
                for variable in self.schema_definition.variables
            ),
        )

    def schema(self) -> InstrumentSchema:
        return self.schema_definition

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.probe.guide(language=language).with_schema(self.schema_definition)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        probe = self.probe.probe
        instrument = self.instrument_id
        first = self.schema_definition.variables[0].name
        return _example_page(
            f"THEMIS {probe.upper()} {instrument.upper()} Example",
            f"""# THEMIS {probe.upper()} {instrument.upper()} Example

```python
import sopran as spn

th = spn.themis
time = spn.day("2008-02-26")

{first} = th.{probe}.{instrument}.{first}.load(time)
plot_result = th.{probe}.{instrument}.{first}.plot(time)
```
""",
        )

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise _unknown_variable_error(
            probe=self.probe.probe,
            instrument=self.instrument_id,
            name=name,
            schema=self.schema_definition,
        )


class ThemisFgmInstrument(_ThemisInstrument):
    instrument_id = "fgm"
    schema_definition = THEMIS_FGM_SCHEMA

    def __init__(self, probe: ThemisProbe) -> None:
        super().__init__(probe)
        probe_id = probe.probe_id
        self.magnetic_field: ThemisVariableEndpoint = ThemisVariableEndpoint(
            self,
            THEMIS_MAGNETIC_FIELD,
            lambda path, _mode: read_fgm_field(path, probe_id, frame="gse", extra=_EXTRA),
        )
        self.magnetic_field_gsm: ThemisVariableEndpoint = ThemisVariableEndpoint(
            self,
            THEMIS_MAGNETIC_FIELD_GSM,
            lambda path, _mode: read_fgm_field(path, probe_id, frame="gsm", extra=_EXTRA),
        )
        self.b: ThemisVariableEndpoint = self.magnetic_field
        self.b_gsm: ThemisVariableEndpoint = self.magnetic_field_gsm


class ThemisStateInstrument(_ThemisInstrument):
    instrument_id = "state"
    schema_definition = THEMIS_STATE_SCHEMA

    def __init__(self, probe: ThemisProbe) -> None:
        super().__init__(probe)
        probe_id = probe.probe_id
        self.position: ThemisVariableEndpoint = ThemisVariableEndpoint(
            self,
            THEMIS_POSITION,
            lambda path, _mode: read_state_position(path, probe_id, frame="gse", extra=_EXTRA),
        )
        self.position_gsm: ThemisVariableEndpoint = ThemisVariableEndpoint(
            self,
            THEMIS_POSITION_GSM,
            lambda path, _mode: read_state_position(path, probe_id, frame="gsm", extra=_EXTRA),
        )
        self.pos: ThemisVariableEndpoint = self.position
        self.pos_gsm: ThemisVariableEndpoint = self.position_gsm


class ThemisEsaInstrument(_ThemisInstrument):
    instrument_id = "esa"
    schema_definition = THEMIS_ESA_SCHEMA

    def __init__(self, probe: ThemisProbe) -> None:
        super().__init__(probe)
        endpoints = {
            variable.name: ThemisVariableEndpoint(
                self, variable, _esa_reader(probe.probe_id, variable.name), esa=True
            )
            for variable in THEMIS_ESA_SCHEMA.variables
        }
        self.ion_energy_flux: ThemisVariableEndpoint = endpoints["ion_energy_flux"]
        self.electron_energy_flux: ThemisVariableEndpoint = endpoints["electron_energy_flux"]
        self.ion_density: ThemisVariableEndpoint = endpoints["ion_density"]
        self.ion_velocity: ThemisVariableEndpoint = endpoints["ion_velocity"]
        self.electron_density: ThemisVariableEndpoint = endpoints["electron_density"]
        self.ion_data_quality: ThemisVariableEndpoint = endpoints["ion_data_quality"]
        self.electron_data_quality: ThemisVariableEndpoint = endpoints["electron_data_quality"]
        self.ion_eflux: ThemisVariableEndpoint = self.ion_energy_flux
        self.electron_eflux: ThemisVariableEndpoint = self.electron_energy_flux


def _esa_reader(probe_id: str, name: str) -> Callable[[Path, EsaMode], xr.DataArray]:
    species, quantity = _ESA_QUANTITIES[name]

    def read(path: Path, mode: EsaMode) -> xr.DataArray:
        return read_esa_variable(
            path, probe_id, species=species, mode=mode, quantity=quantity, extra=_EXTRA
        )

    return read


class ThemisVariableEndpoint:
    def __init__(
        self,
        instrument: _ThemisInstrument,
        schema: VariableSchema,
        reader: Callable[[Path, EsaMode], xr.DataArray],
        *,
        esa: bool = False,
    ) -> None:
        self.instrument = instrument
        self._schema = schema
        self._reader = reader
        self._esa = esa
        self.name = schema.name

    @property
    def dataset_id(self) -> str:
        return f"{self.instrument.dataset_prefix}.{self.name}"

    def info(self) -> InfoPage:
        lines = [
            f"description: {self._schema.description}",
            f"dims: {self._schema.dims}",
            f"units: {self._schema.units}",
            f"frame: {self._schema.frame or 'none'}",
            f"time: {self._schema.time_label() or 'UTC'}",
            f"quality: {self._schema.quality or 'none'}",
            f"aliases: {', '.join(self._schema.aliases) or 'none'}",
            f"coverage: from {LAUNCH_DATE} (launch)",
        ]
        if self._esa:
            lines.append("mode: 'reduced' (default, ~3 s), 'full', or 'burst'")
        return InfoPage(title=self.dataset_id, lines=tuple(lines))

    def schema(self) -> VariableSchema:
        return self._schema

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.instrument.guide(language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        probe = self.instrument.probe.probe
        instrument = self.instrument.instrument_id
        if "component" in self._schema.dims:
            plot_line = f'item = th.{probe}.{instrument}.{self.name}.lines(time, components="xyz")'
        elif "energy_bin" in self._schema.dims:
            plot_line = f"item = th.{probe}.{instrument}.{self.name}.spectrogram(time)"
        else:
            plot_line = f"item = th.{probe}.{instrument}.{self.name}.line(time)"
        return _example_page(
            f"THEMIS {probe.upper()} {instrument.upper()} {self.name} Example",
            f"""# THEMIS {probe.upper()} {instrument.upper()} {self.name} Example

```python
import sopran as spn

th = spn.themis
time = spn.day("2008-02-26")

{self.name} = th.{probe}.{instrument}.{self.name}.load(time)
{plot_line}
plot_result = spn.stack(item).plot()
```
""",
        )

    @property
    def _key(self) -> tuple[str, str]:
        return self.instrument.probe.probe_id, self.instrument.instrument_id

    @property
    def _directory(self) -> str:
        return themis_directory(*self._key)

    @property
    def _dataset(self) -> str:
        return themis_dataset(*self._key)

    def plan(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        mode: EsaMode = "reduced",
    ) -> LoadPlan:
        """Daily files a ``load()`` over ``time`` reads and where they are now (no network)."""

        time = _bound_time(self, time)
        mission = self.instrument.probe.mission
        inside, outside = _coverage(time, self._key)
        planned = [self._unavailable(unit) for unit in outside]
        if inside is not None:
            planned.extend(daily_cdf_plan(mission.files, self._directory, self._dataset, inside))
        years = sorted({int(label[:4]) for label in (inside.days() if inside is not None else ())})
        parameters: dict[str, Any] = {
            "probe": self.instrument.probe.probe,
            "spacecraft": self.instrument.probe.probe_id,
            "instrument": self.instrument.instrument_id,
        }
        if self._esa:
            parameters["mode"] = mode
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=tuple(planned),
            parameters=parameters,
            download=mission.download if download is None else resolve_download_mode(download),
            remote_directories=tuple(themis_remote_dir(*self._key, year) for year in years),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        mode: EsaMode = "reduced",
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Read the daily files for ``time``, retrieving missing ones per ``download``.

        ``mode`` selects the ESA mode (``reduced``, ``full`` or ``burst``) and is
        ignored for FGM. Days without data are listed in ``result.availability``
        with a reason and give an empty result by default; ``missing="warn"`` or
        ``"error"`` reports them.
        """

        time = _bound_time(self, time)
        validate_missing_mode(missing)
        mission = self.instrument.probe.mission
        policy = mission.download if download is None else resolve_download_mode(download)
        probe_id = self.instrument.probe.probe_id
        inside, outside = _coverage(time, self._key)
        units = list(outside)
        arrays: list[xr.DataArray] = []
        paths: list[Path] = []
        if inside is not None:
            found, absent = daily_cdf_paths(
                mission.files, self._directory, self._dataset, inside, policy
            )
            units.extend(absent)
            for path in found:
                array = self._reader(path, mode)
                arrays.append(array)
                paths.append(path)
                unit = _no_records(array, path, inside, self._directory)
                if unit is not None:
                    units.append(unit)
        units.sort(key=lambda unit: unit.time.start if unit.time is not None else time.start)
        array = (
            select_cdf_interval(arrays, time) if arrays else _empty_array(self._schema, self._esa)
        )
        array.name = self.name
        array.attrs.update(
            {
                "units": self._schema.units,
                "description": self._schema.description,
                "spacecraft": probe_id,
                "time_scale": "UTC",
                "source": (
                    "NASA SPDF THEMIS Level 1 state"
                    if self.instrument.instrument_id == "state"
                    else "NASA SPDF/CDAWeb THEMIS Level 2"
                ),
            }
        )
        if self._schema.time_reference is not None:
            array.attrs["time_reference"] = self._schema.time_reference
        if self._schema.frame:
            array.attrs["frame"] = self._schema.frame
        if self._esa:
            array.attrs["esa_mode"] = mode
        array.attrs.pop("source_file", None)
        availability = Availability(time, tuple(units))
        availability.report(missing, label=self._label())
        return SopranArray(
            name=self.name,
            time=time,
            schema=self._schema,
            files=tuple(paths),
            xr=array,
            availability=availability,
        )

    def plot(self, time: TimeRange | None = None, **kwargs: Any) -> Any:
        load_options = _pop_load_options(kwargs)
        return self.load(time, **load_options).plot(**kwargs)

    def line(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        name: str | None = None,
        **load_options: Any,
    ) -> PlotItem:
        time = _bound_time(self, time)
        from sopran.core.plotting import line

        return line(
            lambda: self.load(time, **load_options).to_xarray(),
            x=x,
            name=name or self.name,
        )

    def lines(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        components: str | tuple[str, ...] | list[str] | None = None,
        component_dim: str = "component",
        name: str | None = None,
        **load_options: Any,
    ) -> PlotItem:
        time = _bound_time(self, time)
        from sopran.core.plotting import lines

        return lines(
            lambda: self.load(time, **load_options).to_xarray(),
            x=x,
            components=components,
            component_dim=component_dim,
            name=name or self.name,
        )

    def spectrogram(
        self,
        time: TimeRange | None = None,
        *,
        y: str = "energy",
        x: str = "time",
        name: str | None = None,
        log_color: bool | None = None,
        yscale: str | None = None,
        **load_options: Any,
    ) -> PlotItem:
        time = _bound_time(self, time)
        from sopran.core.plotting import spectrogram

        schema = self.schema()
        return spectrogram(
            lambda: self.load(time, **load_options).to_xarray(),
            x=x,
            y=y,
            name=name or self.name,
            log_color=schema.log_scale if log_color is None else bool(log_color),
            yscale=yscale or schema.default_yscale(y),
        )

    def _label(self) -> str:
        probe = self.instrument.probe.probe.upper()
        instrument = self.instrument.instrument_id.upper()
        return f"THEMIS {probe} {instrument} {self.name} ({self.dataset_id})"

    def _unavailable(self, unit: MissingUnit) -> PlannedFile:
        assert unit.time is not None
        label = unit.time.start.date().isoformat()
        folder, _stem, display = daily_cdf_relative(self._directory, self._dataset, label)
        relative = f"{folder}/{display}"
        return PlannedFile(
            provider_path=relative,
            status="unavailable",
            raw_path=self.instrument.probe.mission.files.raw_relative(relative),
            time=unit.time,
            note=unit.detail,
        )


def _pop_load_options(kwargs: dict[str, Any]) -> dict[str, Any]:
    return {key: kwargs.pop(key) for key in ("download", "mode", "missing") if key in kwargs}


def _coverage(
    selected: TimeRange, key: tuple[str, str]
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the archive's coverage and the days before it."""

    first = LAUNCH_DATE
    start = day(first).start
    outside = tuple(
        MissingUnit(
            day(label),
            "outside_coverage",
            detail=f"THEMIS was launched on {first}; {themis_dataset(*key)} has no earlier files",
        )
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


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


def _empty_array(schema: VariableSchema, esa: bool) -> xr.DataArray:
    import xarray as xr

    times = np.array([], dtype="datetime64[ns]")
    if schema.dims == ("time",):
        array = xr.DataArray(np.empty(0), dims=("time",), coords={"time": times})
    elif "component" in schema.dims:
        array = xr.DataArray(
            np.empty((0, 3)),
            dims=("time", "component"),
            coords={"time": times, "component": ["x", "y", "z"]},
        )
    else:
        array = xr.DataArray(
            np.empty((0, 0)),
            dims=("time", "energy_bin"),
            coords={
                "time": times,
                "energy_bin": np.arange(0),
                "energy": (("time", "energy_bin"), np.empty((0, 0)), {"units": "eV"}),
            },
        )
    if esa:
        array = array.assign_coords({INTEGRATION_COORD: ("time", np.empty(0), {"units": "s"})})
    if schema.quality is not None:
        array = array.assign_coords({schema.quality: ("time", np.empty(0))})
    return array


def _read_guide(*, title: str, language: str = "ja") -> GuidePage:
    if language not in _GUIDE_LANGUAGES:
        raise ValueError(f"THEMIS guide language is not available: {language}")
    package = files("sopran.missions.themis")
    resource_name = "README.ja.md" if language == "ja" else "README.md"
    markdown = package.joinpath(resource_name).read_text(encoding="utf-8")
    translations = {
        available_language: package.joinpath(
            "README.ja.md" if available_language == "ja" else "README.md"
        ).read_text(encoding="utf-8")
        for available_language in _GUIDE_LANGUAGES
        if available_language != language
    }
    sources = {
        available_language: "sopran.missions.themis/"
        + ("README.ja.md" if available_language == "ja" else "README.md")
        for available_language in _GUIDE_LANGUAGES
        if available_language != language
    }
    return GuidePage(
        title=title,
        markdown=markdown,
        source=f"sopran.missions.themis/{resource_name}",
        url=_PUBLIC_DOC_URLS[language],
        urls=_PUBLIC_DOC_URLS,
        language=language,
        available_languages=_GUIDE_LANGUAGES,
        translations=translations,
        sources=sources,
    )


def _example_page(title: str, markdown: str) -> GuidePage:
    return GuidePage(
        title=title,
        markdown=markdown,
        source="sopran.missions.themis.examples",
    )


def _unknown_variable_error(
    *,
    probe: str,
    instrument: str,
    name: str,
    schema: InstrumentSchema,
) -> AttributeError:
    variable_names = tuple(variable.name for variable in schema.variables)
    aliases = {alias: variable.name for variable in schema.variables for alias in variable.aliases}
    candidates = (*variable_names, *aliases)
    matches = get_close_matches(name, candidates, n=1, cutoff=0.4)
    suggestion = aliases.get(matches[0], matches[0]) if matches else variable_names[0]
    available = "\n".join(f"  {variable.name}" for variable in schema.variables)
    probe_path = probe.lower()
    instrument_path = instrument.lower()
    return AttributeError(
        f"THEMIS.{probe.upper()}.{instrument.upper()} has no variable {name!r}.\n\n"
        f"Available variables:\n{available}\n\n"
        f"Did you mean:\n  {suggestion}?\n\n"
        f"Try:\n"
        f"  th.{probe_path}.{instrument_path}.info()\n"
        f"  th.{probe_path}.{instrument_path}.{suggestion}.load(time)"
    )


def _bound_time(endpoint: ThemisVariableEndpoint, time: TimeRange | None) -> TimeRange:
    """Return ``time``, else the time of the view the mission is bound to."""

    if time is not None:
        return time
    view = endpoint.instrument.probe.mission.view
    if view is not None and view.time is not None:
        return cast(TimeRange, view.time)
    raise _missing_time_error(endpoint)


def _missing_time_error(endpoint: ThemisVariableEndpoint) -> ValueError:
    probe = endpoint.instrument.probe.probe.upper()
    instrument = str(endpoint.instrument.instrument_id).upper()
    probe_path = endpoint.instrument.probe.probe.lower()
    instrument_path = str(endpoint.instrument.instrument_id).lower()
    variable = endpoint.name
    return ValueError(
        f"Time range is required for THEMIS.{probe}.{instrument}.{variable}.\n\n"
        'Examples:\n  time = spn.period("2008-02-26", "2008-02-27")\n'
        f"  th.{probe_path}.{instrument_path}.{variable}.load(time)\n\n"
        "Or use a Project case:\n"
        f"  case.themis.{probe_path}.{instrument_path}.{variable}.load()"
    )
