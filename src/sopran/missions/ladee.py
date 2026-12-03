"""Calibrated LADEE LDEX dust impacts, NMS mass scans and UVS spectra (PDS4).

Products are chosen by time without listing the archive where the file names say
when they were taken: LDEX impact tables cover fixed day ranges
(``mass_YYDDD_YYDDD``), NMS science products start at the time in their name
(``nms_cal_sci_<seq>_<YYYYMMDD>_<HHMMSS>``) and UVS spectra belong to the
activities listed in the bundle's activity log.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, cast

import pandas as pd

from sopran.core.archive import ArchiveFiles, list_archive_files
from sopran.core.availability import (
    Availability,
    MissingMode,
    MissingReason,
    MissingUnit,
    validate_missing_mode,
)
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DecodeError
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.pds4 import (
    Pds4Product,
    Pds4TableSource,
    code_example,
    coverage_note,
    days_in,
    doc_guide,
    label_coverage,
    overlaps,
    read_pds4_table,
    within,
)
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.sources import register_source
from sopran.core.store import Store
from sopran.core.tables import SopranTables
from sopran.core.time import TimeRange
from sopran.core.time import day as utc_day

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.view import View

_BASE = "https://pdsatmospheres.nmsu.edu/PDS/data/PDS4/LADEE/"
_DOCS = "data/lunar-observations/"
_LDEX_DIRECTORY = "ldex_bundle/data_calibrated/mass/"
_NMS_DIRECTORY = "nms_bundle/data_calibrated/"
_UVS_DIRECTORY = "uvs_bundle/data_calibrated/"
_UVS_CALIBRATION = "uvs_bundle/calibration/"
_UVS_ACTIVITY_LOG = "uvs_bundle/document/activity_log.csv"
#: LDEX impact tables in ldex_bundle/data_calibrated/mass/ (archive listing). Each
#: covers the inclusive day-of-year range in its name; the tables run without gaps.
_LDEX_PRODUCTS = (
    "13297_13304",
    "13305_13314",
    "13315_13324",
    "13325_13334",
    "13335_13344",
    "13345_13354",
    "13355_13364",
    "13365_14009",
    "14010_14019",
    "14020_14029",
    "14030_14039",
    "14040_14049",
    "14050_14059",
    "14060_14069",
    "14070_14079",
    "14080_14089",
    "14090_14099",
    "14100_14108",
)
_LDEX_COVERAGE = ("2013-10-24", "2014-04-18")
#: First and last nms_cal_sci products (2013-09-14T18:30:37Z, 2014-04-18T03:11:27Z).
_NMS_COVERAGE = ("2013-09-14", "2014-04-18")
#: First and last activities of uvs_bundle/document/activity_log.csv.
_UVS_COVERAGE = ("2013-09-14", "2014-04-18")
_NMS_NAME = re.compile(r"nms_cal_sci_\d+_(\d{8})_(\d{6})\.xml")
#: Directory letter of each activity type: every one of the 1890 activities in the
#: activity log lives in data_calibrated/<Number:04d><letter>/.
_UVS_LETTERS = {
    "almost_limb": "A",
    "almost_occultation": "O",
    "backward limb with nod": "L",
    "backward limb without nod": "L",
    "dark cal": "D",
    "forward limb with nod": "F",
    "forward limb without nod": "F",
    "north limb with nod": "N",
    "north limb without nod": "N",
    "occultation": "O",
    "ram_only": "R",
    "sodium_tail": "T",
    "solar cal": "C",
    "solar viewer boresight cal": "C",
    "south limb with nod": "S",
    "south limb without nod": "S",
    "star cal": "C",
    "surface_cal": "G",
    "telescope boresight cal": "C",
    "unrecognized": "U",
}
#: The activity log starts each activity at the end of its first spectrum; widen the
#: search so spectra whose labels overlap the request are found.
_UVS_MARGIN = timedelta(minutes=1)

LDEX_SCHEMA = InstrumentSchema(
    "ladee",
    "ldex",
    tuple(
        VariableSchema(
            name,
            ("time",),
            units,
            description=description,
            time_scale="UTC",
            time_reference="instant",  # TIME: "Time of impact in UTC."
        )
        for name, units, description in (
            ("MASS", "Kilogram", "Calibrated mass of the impacting dust grain."),
            ("MCP_CHARGE", "Coulomb", "Impact plasma charge measured by the MCP."),
            ("TARGET_CHARGE", "Coulomb", "Impact plasma charge measured on the target."),
            ("VELOCITY", "Km/S", "Impact velocity of the dust grain."),
            ("QUALITY", None, "Quality flag of the LDEX team."),
            ("SATURATED", None, "0 when neither target nor MCP saturated."),
        )
    ),
)
NMS_SCHEMA = InstrumentSchema(
    "ladee",
    "nms",
    (
        VariableSchema("Time", ("record",), "Seconds", description="Spacecraft clock seconds."),
        VariableSchema(
            "Integration_Period", ("record",), "Seconds", description="Integration period."
        ),
        VariableSchema(
            "Mass", ("record",), "Amu Per Elementary Charge", description="Mass/charge."
        ),
        VariableSchema(
            "Counts_Per_Second", ("record",), "Hertz", description="Calibrated count rate."
        ),
    ),
)
UVS_SCHEMA = InstrumentSchema(
    "ladee",
    "uvs",
    (
        VariableSchema(
            "Flux",
            ("wavelength",),
            "Watt * Nanometer**-1 * Meter**-2 * Steradian**-1",
            description="Calibrated radiance of one spectrum; start_utc/stop_utc in attrs.",
        ),
    ),
)
_SUMMARY = {
    "ja": (
        "LADEEのLDEX衝突イベント、NMS質量走査、UVSスペクトルの校正済みPDS4製品を読みます。"
        "`load(time)`は期間に重なる製品を選び、`SopranTables`で返します。"
    ),
    "en": (
        "Calibrated LADEE LDEX impacts, NMS mass scans and UVS spectra (PDS4). "
        "`load(time)` picks the products that overlap the interval and returns `SopranTables`."
    ),
}


def _doy_start(value: str) -> datetime:
    return datetime(2000 + int(value[:2]), 1, 1, tzinfo=UTC) + timedelta(days=int(value[2:]) - 1)


def _ldex_span(name: str) -> TimeRange:
    first, last = name.split("_")
    return TimeRange(_doy_start(first), _doy_start(last) + timedelta(days=1))


def _intersection(first: TimeRange, second: TimeRange) -> TimeRange | None:
    start, stop = max(first.start, second.start), min(first.stop, second.stop)
    return TimeRange(start, stop) if start < stop else None


def _nms_start(name: str) -> datetime | None:
    match = _NMS_NAME.fullmatch(PurePosixPath(name).name)
    if match is None:
        return None
    return datetime.strptime(match[1] + match[2], "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def _months(time: TimeRange) -> list[str]:
    months: list[str] = []
    for label in time.days():
        month = label[:7]
        if month not in months:
            months.append(month)
    return months


class LadeeProducts:
    """Common exploration and result handling of one LADEE product family."""

    instrument = ""
    coverage: tuple[str, str] = ("", "")

    def __init__(self, mission: Ladee, schema: InstrumentSchema, source: Pds4TableSource) -> None:
        self.mission = mission
        self._schema = schema
        self.source = source

    @property
    def dataset_id(self) -> str:
        return f"ladee.{self.instrument}"

    def schema(self) -> InstrumentSchema:
        return self._schema

    def info(self) -> InfoPage:
        first, last = self.coverage
        return InfoPage(
            self.dataset_id,
            (
                f"coverage: {first} to {last}",
                "returns: SopranTables, one native xarray.Dataset per archive product",
                "select by time (default: the View's time) or by product=<label path>",
                *(f"{item.name}: {item.description}" for item in self._schema.variables),
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language).with_schema(self._schema)

    def _required(self, time: TimeRange | None) -> TimeRange:
        selected = time or self.mission.time
        if selected is None:
            first, _ = self.coverage
            raise ValueError(
                f"{self.dataset_id} needs a time range or a product label: pass "
                f'spn.period("{first}", ...) or product="<label path>"'
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.source.download if download is None else resolve_download_mode(download)

    def _in_coverage(self, time: TimeRange) -> list[tuple[str, TimeRange]]:
        first, last = self.coverage
        return [(label, part) for label, part in days_in(time) if within(label, first, last)]

    def _unavailable(self, time: TimeRange) -> list[PlannedFile]:
        first, last = self.coverage
        return [
            PlannedFile(
                self.source.directory,
                "unavailable",
                time=part,
                note=coverage_note(self.dataset_id, first, last),
            )
            for label, part in days_in(time)
            if not within(label, first, last)
        ]

    def _outside_units(self, time: TimeRange) -> list[MissingUnit]:
        first, last = self.coverage
        return [
            MissingUnit(
                part,
                "outside_coverage",
                self.source.directory,
                coverage_note(self.dataset_id, first, last),
            )
            for label, part in days_in(time)
            if not within(label, first, last)
        ]

    def _result(
        self,
        time: TimeRange | None,
        tables: list[xr.Dataset],
        files: list[Path],
        units: list[MissingUnit],
        missing: MissingMode,
    ) -> SopranTables:
        availability = Availability(time, tuple(units))
        availability.report(missing, label=self.dataset_id, stacklevel=4)
        return SopranTables(self.dataset_id, time, tuple(tables), tuple(files), availability)

    def _plan(
        self,
        time: TimeRange | None,
        files: Iterable[PlannedFile],
        *,
        product: str | None = None,
        remote_directories: tuple[str, ...] = (),
        notes: tuple[str, ...] = (),
    ) -> LoadPlan:
        return LoadPlan(
            self.dataset_id,
            time,
            tuple(files),
            parameters={"product": product},
            download=self.source.download,
            remote_directories=remote_directories,
            notes=notes,
        )

    def _read(
        self,
        resolved: Pds4Product,
        time: TimeRange | None,
        tables: list[xr.Dataset],
        files: list[Path],
        units: list[MissingUnit],
    ) -> bool:
        """Append the product's table, or the reason it has none; True when appended."""

        unit = resolved.missing_unit(time)
        if unit is not None or resolved.label is None:
            units.append(unit or MissingUnit(time, "not_in_archive", resolved.provider_path))
            return False
        data = self._read_label(resolved.label, time)
        if data is None:
            units.append(MissingUnit(time, "no_records", resolved.provider_path))
            return False
        tables.append(data)
        files.extend(resolved.files)
        return True

    def _read_label(self, label: Path, time: TimeRange | None) -> xr.Dataset | None:
        """Whole product when its label overlaps ``time``; ``None`` otherwise."""

        if time is not None and not overlaps(label_coverage(label), time):
            return None
        return self.source.read_product(label)


class Ldex(LadeeProducts):
    """LDEX dust impacts: one table per archive product, cropped to the interval (UTC)."""

    instrument = "ldex"
    coverage = _LDEX_COVERAGE

    def example(self) -> GuidePage:
        return code_example(
            "ladee.ldex example",
            """
import sopran as spn

impacts = spn.ladee.ldex.load(spn.period("2013-10-24T17:43", "2013-10-24T17:45"))
print(impacts.availability.summary())
""",
            source="sopran.missions.ladee",
        )

    def _products(self, time: TimeRange) -> list[tuple[str, TimeRange]]:
        selected = []
        for name in _LDEX_PRODUCTS:
            part = _intersection(_ldex_span(name), time)
            if part is not None:
                selected.append((f"mass_{name}.xml", part))
        return selected

    def plan(self, time: TimeRange | None = None, *, product: str | None = None) -> LoadPlan:
        """Impact tables a load reads (local checks only)."""

        if product is not None:
            selected = time or self.mission.time
            return self._plan(
                selected, self.source.planned(product, time=selected), product=product
            )
        selected = self._required(time)
        files = self._unavailable(selected)
        for name, part in self._products(selected):
            files.extend(self.source.planned(name, time=part))
        return self._plan(selected, files)

    def load(
        self,
        time: TimeRange | None = None,
        *,
        product: str | None = None,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranTables:
        """Impacts in ``time`` (UTC) from the tables covering it, or from ``product``."""

        mode = validate_missing_mode(missing)
        policy = self._policy(download)
        tables: list[xr.Dataset] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        if product is not None:
            selected = time or self.mission.time
            choices: list[tuple[str, TimeRange | None]] = [(product, selected)]
        else:
            selected = self._required(time)
            units.extend(self._outside_units(selected))
            choices = list(self._products(selected))
        for name, part in choices:
            self._read(self.source.resolve(name, download=policy), part, tables, files, units)
        return self._result(selected, tables, files, units, mode)

    def _read_label(self, label: Path, time: TimeRange | None) -> xr.Dataset | None:
        data = self.source.read_product(label, time=time)
        return data if data.sizes["time"] else None

    def read_product(self, label: Path | str, *, time: TimeRange | None = None) -> xr.Dataset:
        """Read a local impact table, cropped to ``time`` or the View's time."""

        return self.source.read_product(label, time=time or self.mission.time)


class Nms(LadeeProducts):
    """NMS calibrated science products: whole mass scans whose labels overlap the interval.

    Records are stamped in spacecraft-clock seconds (``Time``); the label gives each
    product's UTC start and stop, which select the products.
    """

    instrument = "nms"
    coverage = _NMS_COVERAGE

    def example(self) -> GuidePage:
        return code_example(
            "ladee.nms example",
            """
import sopran as spn

scans = spn.ladee.nms.load(spn.period("2014-03-01T09:00", "2014-03-01T09:30"))
print(len(scans), scans.availability.summary())
""",
            source="sopran.missions.ladee",
        )

    @staticmethod
    def _candidates(names: Iterable[str], time: TimeRange) -> list[str]:
        """Products starting in ``time`` and the last one starting before it."""

        starts = sorted(
            (start, name) for name in dict.fromkeys(names) if (start := _nms_start(name))
        )
        inside = [name for start, name in starts if time.start <= start < time.stop]
        before = [name for start, name in starts if start < time.start]
        return before[-1:] + inside

    def _months(self, time: TimeRange) -> list[str]:
        widened = TimeRange(time.start - timedelta(days=1), time.stop)
        first, last = self.coverage
        return [month for month in _months(widened) if first[:7] <= month <= last[:7]]

    def _local_names(self, months: list[str]) -> list[str]:
        return [
            name for name in self.source.local_products("nms_cal_sci_*.xml") if name[:7] in months
        ]

    def _day_pattern(self, day: str) -> str:
        return self.source.relative(f"{day[:7]}/nms_cal_sci_*_{day.replace('-', '')}_*.xml")

    def plan(self, time: TimeRange | None = None, *, product: str | None = None) -> LoadPlan:
        """Local products overlapping ``time`` and the listings that choose the rest."""

        if product is not None:
            selected = time or self.mission.time
            return self._plan(
                selected, self.source.planned(product, time=selected), product=product
            )
        selected = self._required(time)
        files = self._unavailable(selected)
        months = self._months(selected)
        covered: set[str] = set()
        for name in self._candidates(self._local_names(months), selected):
            label = self.source.local_label(name)
            coverage = None if label is None else label_coverage(label)
            if coverage is None or not overlaps(coverage, selected):
                continue
            files.extend(self.source.planned(name, time=coverage))
            covered.update(coverage.days())
        for day, part in self._in_coverage(selected):
            if day not in covered:
                files.append(
                    PlannedFile(
                        self._day_pattern(day),
                        "remote",
                        url=f"{_BASE}{self.source.directory}{day[:7]}/",
                        time=part,
                        note="products chosen from the provider's monthly directory listing",
                    )
                )
        return self._plan(
            selected,
            files,
            remote_directories=tuple(f"{_BASE}{self.source.directory}{m}/" for m in months),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        product: str | None = None,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranTables:
        """Mass-scan products whose UTC coverage overlaps ``time``, or ``product``."""

        mode = validate_missing_mode(missing)
        policy = self._policy(download)
        tables: list[xr.Dataset] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        if product is not None:
            selected = time or self.mission.time
            resolved = self.source.resolve(product, download=policy)
            self._read(resolved, selected, tables, files, units)
            return self._result(selected, tables, files, units, mode)
        selected = self._required(time)
        units.extend(self._outside_units(selected))
        months = self._months(selected)
        names = self._local_names(months)
        if policy != "never":
            for month in months:
                listed = list_archive_files(
                    f"{_BASE}{self.source.directory}{month}/",
                    timeout_seconds=self.source.files.timeout_seconds,
                )
                names.extend(f"{month}/{name}" for name in listed)
        covered: set[str] = set()
        for name in self._candidates(names, selected):
            resolved = self.source.resolve(name, download=policy)
            if resolved.label is None:
                start = _nms_start(name) or selected.start
                unit = resolved.missing_unit(_intersection(utc_day(start.date()), selected))
                if unit is not None:
                    units.append(unit)
                continue
            coverage = label_coverage(resolved.label)
            if coverage is None or not overlaps(coverage, selected):
                continue
            covered.update(coverage.days())
            self._read(resolved, selected, tables, files, units)
        reason: MissingReason = "not_downloaded" if policy == "never" else "not_in_archive"
        units.extend(
            MissingUnit(part, reason, self._day_pattern(label))
            for label, part in self._in_coverage(selected)
            if label not in covered
        )
        return self._result(selected, tables, files, units, mode)

    def read_product(self, label: Path | str, *, time: TimeRange | None = None) -> xr.Dataset:
        """Read a local product, checking that its label overlaps ``time`` or the View's time."""

        return self.source.read_product(label, time=time or self.mission.time)


class Uvs(LadeeProducts):
    """UVS calibrated spectra on the PDS wavelength grid in nm, one table per spectrum."""

    instrument = "uvs"
    coverage = _UVS_COVERAGE

    def __init__(self, mission: Ladee, source: Pds4TableSource) -> None:
        super().__init__(mission, UVS_SCHEMA, source)
        self.calibration = Pds4TableSource(source.files, _UVS_CALIBRATION, source.download)

    def example(self) -> GuidePage:
        return code_example(
            "ladee.uvs example",
            """
import sopran as spn

spectra = spn.ladee.uvs.load(spn.period("2013-10-23T21:28", "2013-10-23T21:29"))
spectra[0].Flux.plot()
""",
            source="sopran.missions.ladee",
        )

    def _activities(self, catalog: Path, time: TimeRange) -> list[tuple[str, str, TimeRange]]:
        """Activity directories, spectrum name prefixes and intervals overlapping ``time``."""

        try:
            frame = pd.read_csv(
                catalog, usecols=["Number", "Type", "Start", "Stop"], encoding="latin-1"
            )
            starts = pd.to_datetime(frame.Start, format="%y-%j-%H:%M:%S.%f", utc=True)
            stops = pd.to_datetime(frame.Stop, format="%y-%j-%H:%M:%S.%f", utc=True)
        except (KeyError, TypeError, ValueError) as exc:
            raise DecodeError(f"Invalid UVS activity log: {catalog}") from exc
        found = []
        for number, kind, start, stop in zip(frame.Number, frame.Type, starts, stops, strict=True):
            begin = start.to_pydatetime() - _UVS_MARGIN
            end = max(stop, start).to_pydatetime() + _UVS_MARGIN
            if begin >= time.stop or end <= time.start:
                continue
            letter = _UVS_LETTERS.get(str(kind).strip().lower())
            if letter is None:
                raise DecodeError(f"Unknown UVS activity type {kind!r} in {catalog}")
            directory = f"{int(number):04d}{letter}"
            prefix = f"UVS_CAL_{int(number):04d}{letter.lower()}"
            found.append((directory, prefix, TimeRange(begin, end)))
        return found

    def _local_spectra(self, directory: str, prefix: str) -> dict[str, Path]:
        return {
            name: path
            for name, path in self.source.local_products(f"{prefix}_*.XML").items()
            if name.startswith(f"{directory}/")
        }

    def _local_catalog(self) -> Path | None:
        return next(
            (path for path in self.source.files.locations(_UVS_ACTIVITY_LOG) if path.is_file()),
            None,
        )

    def plan(self, time: TimeRange | None = None, *, product: str | None = None) -> LoadPlan:
        """Activity log, wavelength table and the spectra a load reads (local checks only)."""

        calibration = self.calibration.planned("wavelength.xml", role="calibration")
        if product is not None:
            selected = time or self.mission.time
            spectrum = self.source.planned(product, time=selected)
            return self._plan(selected, (*spectrum, *calibration), product=product)
        selected = self._required(time)
        files = self._unavailable(selected)
        if not self._in_coverage(selected):
            return self._plan(selected, files)
        files.extend((self.source.files.planned(_UVS_ACTIVITY_LOG, role="catalog"), *calibration))
        catalog = self._local_catalog()
        if catalog is None:
            note = (
                f"UVS spectra are chosen from {_UVS_ACTIVITY_LOG}; the plan lists them once "
                "the activity log is in the Store."
            )
            return self._plan(selected, files, notes=(note,))
        directories: list[str] = []
        for directory, prefix, span in self._activities(catalog, selected):
            chosen = [
                (name, coverage)
                for name, path in self._local_spectra(directory, prefix).items()
                if (coverage := label_coverage(path)) is not None and overlaps(coverage, selected)
            ]
            for name, coverage in chosen:
                files.extend(self.source.planned(name, time=coverage))
            if not chosen:
                url = f"{_BASE}{self.source.directory}{directory}/"
                directories.append(url)
                files.append(
                    PlannedFile(
                        self.source.relative(f"{directory}/{prefix}_*.XML"),
                        "remote",
                        url=url,
                        time=_intersection(span, selected),
                        note="spectra chosen from the activity directory listing",
                    )
                )
        return self._plan(selected, files, remote_directories=tuple(directories))

    def load(
        self,
        time: TimeRange | None = None,
        *,
        product: str | None = None,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranTables:
        """Spectra whose labels overlap ``time``, or ``product``, on the nm wavelength grid."""

        mode = validate_missing_mode(missing)
        policy = self._policy(download)
        tables: list[xr.Dataset] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        if product is not None:
            selected = time or self.mission.time
            spectra = [self.source.resolve(product, download=policy)]
        else:
            selected = self._required(time)
            units.extend(self._outside_units(selected))
            spectra = self._spectra(selected, policy, files, units)
        wavelengths: xr.Dataset | None = None
        for resolved in spectra:
            if wavelengths is None and resolved.complete:
                calibration = self.calibration.resolve("wavelength.xml", download=policy)
                unit = calibration.missing_unit(selected)
                if unit is not None or calibration.label is None:
                    units.append(
                        unit or MissingUnit(selected, "not_in_archive", calibration.provider_path)
                    )
                    break
                wavelengths = read_pds4_table(calibration.label)
                files.extend(calibration.files)
            if self._read(resolved, selected, tables, files, units) and wavelengths is not None:
                tables[-1] = self._with_wavelength(tables[-1], wavelengths)
        return self._result(selected, tables, files, units, mode)

    def _spectra(
        self,
        time: TimeRange,
        policy: DownloadMode,
        files: list[Path],
        units: list[MissingUnit],
    ) -> list[Pds4Product]:
        """Spectra of the activities overlapping ``time`` whose labels overlap it."""

        if not self._in_coverage(time):
            return []
        catalog = self.source.files.resolve(_UVS_ACTIVITY_LOG, download=policy)
        if catalog.path is None:
            unit = catalog.missing_unit(time)
            units.extend([unit] if unit is not None else [])
            return []
        files.append(catalog.path)
        spectra: list[Pds4Product] = []
        covered: set[str] = set()
        for directory, prefix, span in self._activities(catalog.path, time):
            part = _intersection(span, time) or time
            covered.update(part.days())
            names = [
                name.removeprefix(f"{directory}/")
                for name in self._local_spectra(directory, prefix)
            ]
            if policy != "never":
                listed = list_archive_files(
                    f"{_BASE}{self.source.directory}{directory}/",
                    timeout_seconds=self.source.files.timeout_seconds,
                )
                names.extend(
                    name
                    for name in listed
                    if name.startswith(prefix) and name.upper().endswith(".XML")
                )
            if not names:
                reason: MissingReason = "not_downloaded" if policy == "never" else "not_in_archive"
                pattern = self.source.relative(f"{directory}/{prefix}_*.XML")
                units.append(MissingUnit(part, reason, pattern))
            for name in sorted(dict.fromkeys(names)):
                relative = self.source.relative(f"{directory}/{name}")
                label = self.source.files.resolve(relative, download=policy)
                if label.path is not None and not overlaps(label_coverage(label.path), time):
                    continue
                spectra.append(self.source.resolve(f"{directory}/{name}", download=policy))
        units.extend(
            MissingUnit(part, "no_records", _UVS_ACTIVITY_LOG, "no UVS activity")
            for label, part in self._in_coverage(time)
            if label not in covered
        )
        return spectra

    def read_product(self, label: Path | str, *, wavelength_label: Path | str) -> xr.Dataset:
        """Read a local spectrum with the wavelength table from the calibration collection."""

        return self._with_wavelength(
            self.source.read_product(label), read_pds4_table(wavelength_label)
        )

    def _with_wavelength(self, spectrum: xr.Dataset, wavelengths: xr.Dataset) -> xr.Dataset:
        spectrum = spectrum.assign_coords(
            pixel=("record", wavelengths.Bin.values),
            wavelength=("record", wavelengths.Wavelength.values, {"units": "nm"}),
        ).swap_dims({"record": "wavelength"})
        spectrum.attrs["source_files"] += wavelengths.attrs["source_files"]
        return spectrum


class Ladee:
    """LADEE LDEX impacts, NMS mass scans and UVS spectra from the PDS Atmospheres Node."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        files = ArchiveFiles(store or Store(), "ladee", "pds-atmospheres", _BASE)
        policy = resolve_download_mode(download)
        self.time = time
        self.ldex = Ldex(self, LDEX_SCHEMA, Pds4TableSource(files, _LDEX_DIRECTORY, policy, "TIME"))
        self.nms = Nms(self, NMS_SCHEMA, Pds4TableSource(files, _NMS_DIRECTORY, policy))
        self.uvs = Uvs(self, Pds4TableSource(files, _UVS_DIRECTORY, policy))

    @classmethod
    def from_view(cls, view: View) -> Ladee:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def endpoints(self) -> dict[str, LadeeProducts]:
        return {"ldex": self.ldex, "nms": self.nms, "uvs": self.uvs}

    def info(self) -> InfoPage:
        return InfoPage(
            "LADEE",
            (
                "ldex: Lunar Dust Experiment impact events (2013-10-24 to 2014-04-18)",
                "nms: Neutral Mass Spectrometer calibrated scans (2013-09-14 to 2014-04-18)",
                "uvs: UV/visible spectrometer calibrated spectra (2013-09-14 to 2014-04-18)",
                "source: NASA PDS Atmospheres Node (PDS4)",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return doc_guide("LADEE", _DOCS, _SUMMARY, language=language)

    def example(self) -> GuidePage:
        return self.ldex.example()


register_source("ladee", "sopran.missions.ladee:Ladee.from_view")
