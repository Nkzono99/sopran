"""Apollo 12 SWS and Apollo 14 CPLEE restored daily products."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.availability import Availability, MissingMode, MissingUnit, validate_missing_mode
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.pds4 import (
    Pds4TableSource,
    code_example,
    coverage_note,
    days_in,
    doc_guide,
    read_pds4_table,
    within,
)
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.sources import register_source
from sopran.core.store import Store
from sopran.core.tables import SopranTables

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.core.view import View

_BASE = "https://pds-geosciences.wustl.edu/lunar/"
_DOCS = "data/lunar-observations/"
_SWS_DIRECTORY = "urn-nasa-pds-a12sws_solar_wind_28s_1hr/data/apollo12_sws_28s/"
_CPLEE_DIRECTORY = "urn-nasa-pds-a14cplee/data/"
_ENERGY_COLUMNS = {
    f"{species}_flux_{analyzer}" for species in ("E", "P") for analyzer in ("A", "B")
}
_SUPPORT = "apollo14_cplee_support_data.xml"
Instrument = Literal["sws", "cplee"]
#: First and last day of each restored collection: the daily SWS products run from
#: apollo12_sws_28s_19691119 to _19760325, and the CPLEE support-data label gives
#: 1971-02-05T19:01:14Z to 1973-03-02T15:23:00Z (PDS Geosciences Node).
_COVERAGE: dict[Instrument, tuple[str, str]] = {
    "sws": ("1969-11-19", "1976-03-25"),
    "cplee": ("1971-02-05", "1973-03-02"),
}
#: ALSEP central stations from LROC (https://lroc.im-ldi.com/images/938), MOON_ME.
_SITES: dict[Instrument, tuple[float, float]] = {
    "sws": (-3.0098, 336.5751),
    "cplee": (-3.64419, 342.52232),
}


def _sws_variable(name: str, units: str | None, description: str) -> VariableSchema:
    # EPOCH is "Universal Time" of each ~28-s spectrum; the label does not say where
    # in the cycle the stamp lies.
    return VariableSchema(
        name, ("time",), units, description=description, time_scale="UTC", integration_seconds=28.0
    )


SWS_SCHEMA = InstrumentSchema(
    "apollo",
    "sws",
    (
        _sws_variable("DENSITY", "protons/cm**3", "Proton density."),
        _sws_variable("VEL", "km/s", "Proton bulk speed."),
        _sws_variable("VTH", "km/s", "Proton thermal velocity."),
        _sws_variable("AP_RATIO", None, "Alpha to proton ratio."),
        _sws_variable("EAST", "degrees", "Proton flow angle toward east (solar ecliptic)."),
        _sws_variable("NORTH", "degrees", "Proton flow angle toward north (solar ecliptic)."),
        _sws_variable("FLAG", None, "Packed flag word of the restored 28-s table."),
    ),
)
_CPLEE_FLUX = {
    "E_flux_A": "Electron flux from analyzer A; channel energies in energy_ea (eV).",
    "E_flux_B": "Electron flux from analyzer B; channel energies in energy_eb (eV).",
    "P_flux_A": "Proton flux from analyzer A; channel energies in energy_pa (eV).",
    "P_flux_B": "Proton flux from analyzer B; channel energies in energy_pb (eV).",
}
CPLEE_SCHEMA = InstrumentSchema(
    "apollo",
    "cplee",
    (
        *(
            VariableSchema(
                name,
                ("time", "energy_channel"),
                "/cm**2 s sr eV",
                description=description,
                log_scale=True,
                time_scale="UTC",
            )
            for name, description in _CPLEE_FLUX.items()
        ),
        VariableSchema(
            "mode_step",
            ("time",),
            description="8 in automatic mode; otherwise the manual step.",
            time_scale="UTC",
        ),
    ),
)
_SUMMARY = {
    "ja": (
        "Apollo 12 SWS（28秒）とApollo 14 CPLEEの復元データを日ごとのPDS4表として読みます。"
        "`load(time)`は`SopranTables`を返し、欠けた日の理由を`availability`に記録します。"
    ),
    "en": (
        "Restored Apollo 12 SWS (28 s) and Apollo 14 CPLEE data, read as daily PDS4 tables. "
        "`load(time)` returns `SopranTables` and records why days are missing in `availability`."
    ),
}


class ApolloDailyTable:
    """One restored daily product: plan, load and the native tables of each day."""

    def __init__(
        self,
        mission: Apollo,
        instrument: Instrument,
        source: Pds4TableSource,
        schema: InstrumentSchema,
    ) -> None:
        self.mission = mission
        self.instrument: Instrument = instrument
        self.source = source
        self._schema = schema
        self.support = (
            Pds4TableSource(source.files, source.directory, source.download)
            if instrument == "cplee"
            else None
        )

    @property
    def dataset_id(self) -> str:
        return f"apollo.{self.instrument}"

    @property
    def coverage(self) -> tuple[str, str]:
        return _COVERAGE[self.instrument]

    def schema(self) -> InstrumentSchema:
        return self._schema

    def info(self) -> InfoPage:
        first, last = self.coverage
        return InfoPage(
            self.dataset_id,
            (
                f"coverage: {first} to {last}",
                "returns: SopranTables, one native xarray.Dataset per day",
                *(f"{item.name}: {item.description}" for item in self._schema.variables),
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language).with_schema(self._schema)

    def example(self) -> GuidePage:
        start = "1971-11-10T00:00" if self.instrument == "sws" else "1973-01-01T17:44"
        stop = "1971-11-10T00:02" if self.instrument == "sws" else "1973-01-01T17:45"
        return code_example(
            f"{self.dataset_id} example",
            f"""
import sopran as spn

tables = spn.apollo.{self.instrument}.load(spn.period({start!r}, {stop!r}))
print(tables.availability.summary())
first_day = tables[0] if len(tables) else None
""",
            source="sopran.missions.apollo",
        )

    def _time(self, time: TimeRange | None) -> TimeRange:
        result = time or self.mission.time
        if result is None:
            raise ValueError(
                f"{self.dataset_id} needs a time range: pass "
                f'spn.period("{self.coverage[0]}", ...) or use a View with time.'
            )
        return result

    def _product(self, day: str) -> str:
        date = day.replace("-", "")
        if self.instrument == "sws":
            return f"apollo12_sws_28s_{date}.xml"
        return f"{date[:4]}/apollo14_cplee_{date}.xml"

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        """Daily labels and data tables a load reads (local checks only)."""

        selected = self._time(time)
        first, last = self.coverage
        files: list[PlannedFile] = []
        for day, part in days_in(selected):
            product = self._product(day)
            if not within(day, first, last):
                files.append(
                    PlannedFile(
                        self.source.relative(product),
                        "unavailable",
                        time=part,
                        note=coverage_note(self.dataset_id, first, last),
                    )
                )
                continue
            files.extend(self.source.planned(product, time=part))
        if self.support is not None and any(item.status != "unavailable" for item in files):
            files.extend(self.support.planned(_SUPPORT, role="energy_table"))
        return LoadPlan(
            self.dataset_id,
            selected,
            tuple(files),
            parameters={"instrument": self.instrument},
            download=self.source.download,
            notes=("Days without a restored table give not_in_archive when retrieved.",),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranTables:
        """One native table per day with records in ``time``, cropped to that UTC interval."""

        mode = validate_missing_mode(missing)
        selected = self._time(time)
        policy = self.source.download if download is None else resolve_download_mode(download)
        first, last = self.coverage
        tables: list[xr.Dataset] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        energies: xr.Dataset | None = None
        for day, part in days_in(selected):
            product = self._product(day)
            if not within(day, first, last):
                units.append(
                    MissingUnit(
                        part,
                        "outside_coverage",
                        self.source.relative(product),
                        coverage_note(self.dataset_id, first, last),
                    )
                )
                continue
            resolved = self.source.resolve(product, download=policy)
            unit = resolved.missing_unit(part)
            if unit is not None or resolved.label is None:
                units.append(unit or MissingUnit(part, "not_in_archive", resolved.provider_path))
                continue
            data = self.source.read_product(resolved.label, time=part)
            if data.sizes["time"] == 0:
                units.append(MissingUnit(part, "no_records", resolved.provider_path))
                continue
            if self.support is not None and energies is None:
                support = self.support.resolve(_SUPPORT, download=policy)
                if support.label is not None and support.complete:
                    energies = read_pds4_table(support.label)
                    files.extend(support.files)
                else:
                    detail = "CPLEE channel energies; tables keep energy_channel numbers only"
                    support_unit = support.missing_unit(selected)
                    if support_unit is not None:
                        units.append(
                            MissingUnit(
                                selected,
                                support_unit.reason,
                                support_unit.provider_path,
                                detail,
                            )
                        )
            tables.append(self._with_site(data, energies))
            files.extend(resolved.files)
        availability = Availability(selected, tuple(units))
        availability.report(mode, label=self.dataset_id)
        return SopranTables(self.dataset_id, selected, tuple(tables), tuple(files), availability)

    def read_product(
        self,
        label: Path | str,
        *,
        time: TimeRange | None = None,
        energy_label: Path | str | None = None,
    ) -> xr.Dataset:
        """Read a local daily label (and the CPLEE energy table) without the Store."""

        energies = read_pds4_table(energy_label) if energy_label is not None else None
        return self._with_site(self.source.read_product(label, time=time), energies)

    def _with_site(self, data: xr.Dataset, energies: xr.Dataset | None) -> xr.Dataset:
        lat, lon = _SITES[self.instrument]
        if self.instrument == "cplee":
            # Channel order is defined by the CPLEE table and depends on analyzer
            # and mode. Preserve the native channel and mode_step together.
            renames = {
                data[name].dims[1]: "energy_channel"
                for name in _ENERGY_COLUMNS
                if name in data and data[name].ndim == 2
            }
            if renames:
                data = data.rename_dims(renames)
                data = data.assign_coords(
                    energy_channel=np.arange(1, data.sizes["energy_channel"] + 1)
                )
                if energies is not None:
                    for species, analyzer in (("E", "A"), ("E", "B"), ("P", "A"), ("P", "B")):
                        suffix = species + analyzer
                        values = energies[f"Energy_{suffix}"].values.reshape(-1)
                        name = f"energy_{suffix.lower()}"
                        data = data.assign_coords(
                            {name: ("energy_channel", values, {"units": "eV"})}
                        )
                    data.attrs["source_files"] += energies.attrs["source_files"]
        data.attrs.update(time_scale="UTC", site_source="https://lroc.im-ldi.com/images/938")
        return data.assign_coords(
            site_latitude=((), lat, {"units": "deg", "frame": "MOON_ME"}),
            site_longitude=((), lon, {"units": "deg", "frame": "MOON_ME", "positive": "east"}),
        )


class Apollo:
    """Restored ALSEP solar wind and charged-particle measurements."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        files = ArchiveFiles(store or Store(), "apollo", "pds-geosciences", _BASE)
        policy = resolve_download_mode(download)
        self.time = time
        self.sws = ApolloDailyTable(
            self, "sws", Pds4TableSource(files, _SWS_DIRECTORY, policy, "EPOCH"), SWS_SCHEMA
        )
        self.cplee = ApolloDailyTable(
            self, "cplee", Pds4TableSource(files, _CPLEE_DIRECTORY, policy, "Epoch"), CPLEE_SCHEMA
        )

    @classmethod
    def from_view(cls, view: View) -> Apollo:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def endpoints(self) -> dict[str, ApolloDailyTable]:
        return {"sws": self.sws, "cplee": self.cplee}

    def info(self) -> InfoPage:
        return InfoPage(
            "Apollo",
            (
                "sws: Apollo 12 Solar Wind Spectrometer, restored 28-s spectra (1969-1976)",
                "cplee: Apollo 14 Charged Particle Lunar Environment Experiment (1971-1973)",
                "source: NASA PDS Geosciences Node (PDS4)",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return doc_guide("Apollo SWS and CPLEE", _DOCS, _SUMMARY, language=language)

    def example(self) -> GuidePage:
        return self.sws.example()


register_source("apollo", "sopran.missions.apollo:Apollo.from_view")
