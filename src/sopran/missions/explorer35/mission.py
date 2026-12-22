"""Explorer 35 (AIMP-E) lunar-orbit magnetometer and plasma tables from NASA SPDF.

Explorer 35 orbited the Moon from July 1967 to June 1973 and measured the field and
the solar wind around it. NASA SPDF serves two restored ASCII collections, one file
per year, whose fixed-width layouts are given in the collection READMEs:

- ``gsfc_magnetometer/82s_mag_data_ascii/exp35_mag<YYYY>.txt``: 81.92-s averages of
  the GSFC fluxgate magnetometer. Each record starts with year, day of year, hour,
  minute and second of the start of the average, then field magnitude, GSE vector
  (nT), spacecraft positions in GSE and GSM (Earth radii) and in SSE (lunar radii),
  and a data-quality flag (0 is best).
- ``plasma_probe/3-min_interplanetary_plasma_param/explorer35_3min_plasma<YYYY>.txt``:
  3-min solar wind ion density, thermal speed, flow speed, flow angles and GSE
  velocity from the MIT Faraday cup, followed by GSE and SSE positions. The table
  marks missing positions with 999.999.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.positions import MOON_RADIUS_KM, Positions
from sopran.core.schema import InstrumentSchema, TimeReference, VariableSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/explorer/explorer35/"
_DOCS = public_doc_urls("data/explorer35/")
_LANGUAGES = ("ja", "en")
_XYZ = ("time", "component")
#: Mean Earth radius used to turn the tables' Earth radii into km. The READMEs do not
#: give the radius the positions were computed with.
EARTH_RADIUS_KM = 6371.2
QUALITY_COORD = "data_quality"
_TIME_COLUMNS = ((0, 4), (4, 8), (8, 11), (11, 14), (14, 17))

Span = tuple[int, int]


@dataclass(frozen=True)
class _Table:
    """One yearly ASCII collection on SPDF."""

    key: str
    title: str
    directory: str
    prefix: str
    #: First and last day with records, from the NASA SPASE records of the collections.
    first: str
    last: str
    time_reference: TimeReference | None
    integration_seconds: float | None

    def relative(self, year: int) -> str:
        return f"{self.directory}{self.prefix}{year}.txt"

    @property
    def start(self) -> datetime:
        return datetime.fromisoformat(self.first).replace(tzinfo=UTC)

    @property
    def stop(self) -> datetime:
        last = datetime.fromisoformat(self.last).replace(tzinfo=UTC)
        return last + timedelta(days=1)


MAG_TABLE = _Table(
    "mag",
    "GSFC magnetometer 81.92-s averages",
    "gsfc_magnetometer/82s_mag_data_ascii/",
    "exp35_mag",
    "1967-07-19",
    "1972-02-23",
    "interval_start",
    81.92,
)
PLASMA_TABLE = _Table(
    "plasma",
    "MIT plasma probe 3-min solar wind parameters",
    "plasma_probe/3-min_interplanetary_plasma_param/",
    "explorer35_3min_plasma",
    "1967-07-25",
    "1968-07-03",
    None,
    None,
)


@dataclass(frozen=True)
class _Field:
    """One endpoint: columns of a yearly table, scaled to the schema's units."""

    schema: VariableSchema
    table: _Table
    columns: tuple[Span, ...]
    scale: float = 1.0
    quality: Span | None = None
    note: str | None = None


def _variable(
    name: str,
    dims: tuple[str, ...],
    units: str,
    description: str,
    table: _Table,
    *,
    frame: str | None = None,
    quality: bool = False,
) -> VariableSchema:
    return VariableSchema(
        name,
        dims,
        units,
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference=table.time_reference,
        integration_seconds=table.integration_seconds,
        quality=QUALITY_COORD if quality else None,
    )


_MAG_QUALITY: Span = (279, 282)
MAG_FIELDS = (
    _Field(
        _variable(
            "magnetic_field",
            _XYZ,
            "nT",
            "GSFC magnetometer 81.92-s mean field vector.",
            MAG_TABLE,
            frame="GSE",
            quality=True,
        ),
        MAG_TABLE,
        ((31, 39), (39, 47), (47, 55)),
        quality=_MAG_QUALITY,
    ),
    _Field(
        _variable(
            "magnetic_field_magnitude",
            ("time",),
            "nT",
            "GSFC magnetometer 81.92-s mean field magnitude.",
            MAG_TABLE,
            quality=True,
        ),
        MAG_TABLE,
        ((17, 24),),
        quality=_MAG_QUALITY,
    ),
)
ORBIT_FIELDS = (
    _Field(
        _variable(
            "position_sse",
            _XYZ,
            "km",
            "Spacecraft position relative to the Moon's center, given with each "
            "magnetometer average.",
            MAG_TABLE,
            frame="SSE",
        ),
        MAG_TABLE,
        ((146, 154), (154, 162), (162, 170)),
        scale=MOON_RADIUS_KM,
        note=f"converted from lunar radii with {MOON_RADIUS_KM} km",
    ),
    _Field(
        _variable(
            "position_gse",
            _XYZ,
            "km",
            "Spacecraft position relative to Earth's center, given with each magnetometer average.",
            MAG_TABLE,
            frame="GSE",
        ),
        MAG_TABLE,
        ((106, 114), (114, 122), (122, 130)),
        scale=EARTH_RADIUS_KM,
        note=f"converted from Earth radii with {EARTH_RADIUS_KM} km",
    ),
)
PLASMA_FIELDS = (
    _Field(
        _variable(
            "ion_density",
            ("time",),
            "cm^-3",
            "Faraday cup solar wind ion density.",
            PLASMA_TABLE,
        ),
        PLASMA_TABLE,
        ((17, 23),),
    ),
    _Field(
        _variable(
            "velocity",
            _XYZ,
            "km/s",
            "Faraday cup solar wind flow velocity.",
            PLASMA_TABLE,
            frame="GSE",
        ),
        PLASMA_TABLE,
        ((45, 51), (51, 57), (57, 63)),
    ),
    _Field(
        _variable(
            "flow_speed",
            ("time",),
            "km/s",
            "Faraday cup solar wind flow speed.",
            PLASMA_TABLE,
        ),
        PLASMA_TABLE,
        ((27, 33),),
    ),
    _Field(
        _variable(
            "thermal_speed",
            ("time",),
            "km/s",
            "Faraday cup solar wind ion thermal speed.",
            PLASMA_TABLE,
        ),
        PLASMA_TABLE,
        ((23, 27),),
    ),
)

EXPLORER35_MAG_SCHEMA = InstrumentSchema(
    "explorer35", "mag", tuple(item.schema for item in MAG_FIELDS)
)
EXPLORER35_ORBIT_SCHEMA = InstrumentSchema(
    "explorer35", "orbit", tuple(item.schema for item in ORBIT_FIELDS)
)
EXPLORER35_PLASMA_SCHEMA = InstrumentSchema(
    "explorer35", "plasma", tuple(item.schema for item in PLASMA_FIELDS)
)

_GUIDE = {
    "ja": """# Explorer 35

Explorer 35（AIMP-E）は1967年7月から1973年6月まで月を周回し、月の周りの磁場と太陽風を
観測しました。SOPRANはNASA SPDFが年ごとのASCII表で配布する復元データを読みます。

- `mag.magnetic_field`、`magnetic_field_magnitude`：GSFC磁力計の81.92秒平均の磁場（nT、GSE）。
  時刻は平均区間の始まり（UTC）。`data_quality`座標は探査機の時計の読みの
  品質フラグ（0が最良。1972年に0は無い）。
- `orbit.position_sse`、`position_gse`：磁場の各平均に付いた探査機位置。表の月半径・地球半径を
  SOPRANが1737.4 km・6371.2 kmでkmに直します（配布元は換算に使った半径を書いていません）。
- `plasma.ion_density`、`velocity`（GSE）、`flow_speed`、`thermal_speed`：MITファラデーカップの
  3分ごとの太陽風パラメータ（1967-07-25〜1968-07-03）。表は時刻が区間のどこかを書いていません。

`positions()`は`orbit.position_sse`から月中心の位置を作ります。9だけで埋まった値（プラズマ表の
位置の999.999など）は欠測としてNaNにします。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# Explorer 35

Explorer 35 (AIMP-E) orbited the Moon from July 1967 to June 1973 and measured the field
and the solar wind around it. SOPRAN reads the restored yearly ASCII tables served by
NASA SPDF.

- `mag.magnetic_field`, `magnetic_field_magnitude`: 81.92-s mean field of the GSFC
  magnetometer (nT, GSE). Times mark the start of each average (UTC). The `data_quality`
  coordinate is the provider's flag for the spacecraft clock readings (0 is best; no 1972
  record has 0).
- `orbit.position_sse`, `position_gse`: spacecraft positions given with each field average.
  SOPRAN converts the tables' lunar and Earth radii to km with 1737.4 km and 6371.2 km (the
  provider does not state the radii it used).
- `plasma.ion_density`, `velocity` (GSE), `flow_speed`, `thermal_speed`: 3-min solar wind
  parameters of the MIT Faraday cup (1967-07-25 to 1968-07-03). The table does not say
  where in the interval its times lie.

`positions()` builds Moon-centered positions from `orbit.position_sse`. Values filled with
nines (such as 999.999 for missing positions in the plasma table) become NaN.

See the public documentation for details: {url}
""",
}

_EXAMPLE = """
import sopran as spn

view = spn.view(time=spn.period("1967-10-01T00:00", "1967-10-02T00:00"))
field = view.explorer35.mag.magnetic_field.load()
density = view.explorer35.plasma.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
"""


def _guide_page(title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"Explorer 35 guide language is not available: {language}")
    pages = {lang: _GUIDE[lang].format(url=_DOCS[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source="sopran.missions.explorer35",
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
        source="sopran.missions.explorer35.examples",
    )


def _numbers(lines: list[str], span: Span) -> np.ndarray:
    """Float values of one fixed-width column; blanks and fields of nines become NaN."""

    start, stop = span
    width = stop - start - 1  # each field's width includes the separating blank
    tokens = [line[start:stop].strip() for line in lines]
    values = np.array([token or "nan" for token in tokens], dtype=float)
    fill = np.array(
        [
            len(token.lstrip("-")) >= width and set(token.lstrip("-")) <= {"9", "."}
            for token in tokens
        ],
        dtype=bool,
    )
    values[fill] = np.nan
    return values


def _times(lines: list[str]) -> np.ndarray:
    """UTC times from the year, day-of-year, hour, minute and second columns."""

    year, doy, hour, minute, second = (
        np.array([line[start:stop] for line in lines], dtype=np.int64)
        for start, stop in _TIME_COLUMNS
    )
    days = (year - 1970).astype("datetime64[Y]").astype("datetime64[D]") + (doy - 1)
    seconds = hour * 3600 + minute * 60 + second
    times: np.ndarray = days.astype("datetime64[ns]") + seconds.astype("timedelta64[s]")
    return times


def read_table(
    path: Path | str, field: _Field, time: TimeRange | None = None
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Times, values and quality flags of one field from a local yearly table.

    Records are kept when their time stamp falls in the half-open ``time`` range.
    """

    width = max(stop for _start, stop in (*field.columns, *_TIME_COLUMNS))
    if field.quality is not None:
        width = max(width, field.quality[1])
    text = Path(path).read_text(encoding="ascii", errors="replace")
    lines = [line.ljust(width) for line in text.splitlines() if line.strip()]
    try:
        times = _times(lines)
    except ValueError as exc:
        raise DecodeError(f"Unreadable time columns in {path}") from exc
    if time is not None:
        start = np.datetime64(time.start.replace(tzinfo=None), "ns")
        stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
        inside = np.flatnonzero((times >= start) & (times < stop))
        lines = [lines[index] for index in inside]
        times = times[inside]
    try:
        columns = [_numbers(lines, span) * field.scale for span in field.columns]
        quality = _numbers(lines, field.quality) if field.quality is not None else None
    except ValueError as exc:
        raise DecodeError(f"Unreadable {field.schema.name} columns in {path}") from exc
    values = np.column_stack(columns) if len(columns) > 1 else columns[0]
    if len(columns) > 1 and not lines:
        values = np.empty((0, len(columns)))
    order = np.argsort(times, kind="stable")
    return (
        times[order],
        values[order],
        quality[order] if quality is not None else None,
    )


def _years(selected: TimeRange) -> list[tuple[int, TimeRange]]:
    """Part of ``selected`` in each calendar year it touches."""

    parts: list[tuple[int, TimeRange]] = []
    year = selected.start.year
    while True:
        first = datetime(year, 1, 1, tzinfo=UTC)
        after = datetime(year + 1, 1, 1, tzinfo=UTC)
        if first >= selected.stop:
            break
        start = max(first, selected.start)
        stop = min(after, selected.stop)
        if start < stop:
            parts.append((year, TimeRange(start, stop)))
        year += 1
    return parts


class Explorer35Variable:
    """One variable read from the yearly Explorer 35 tables."""

    def __init__(self, mission: Explorer35, instrument: str, spec: _Field) -> None:
        self.mission = mission
        self.instrument = instrument
        self.spec = spec

    @property
    def name(self) -> str:
        return self.spec.schema.name

    @property
    def dataset_id(self) -> str:
        return f"explorer35.{self.instrument}.{self.name}"

    @property
    def table(self) -> _Table:
        return self.spec.table

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.dataset_id}>"

    def schema(self) -> VariableSchema:
        return self.spec.schema

    def info(self) -> InfoPage:
        schema = self.spec.schema
        lines = [
            f"description: {schema.description}",
            f"dims: {', '.join(schema.dims)}",
            f"units: {schema.units}",
            f"frame: {schema.frame or 'none'}",
            f"time: {schema.time_label()}",
            f"quality: {schema.quality or 'none'}",
            f"source: NASA SPDF Explorer 35 {self.table.title} (yearly ASCII tables)",
            f"coverage: {self.table.first} to {self.table.last}",
        ]
        if self.spec.note:
            lines.append(f"note: {self.spec.note}")
        return InfoPage(title=self.dataset_id, lines=tuple(lines))

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.instrument(self.instrument).guide(language=language)

    def example(self) -> GuidePage:
        return _example_page(
            f"Explorer 35 {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("1967-10-01T00:00", "1967-10-02T00:00"))
endpoint = view.explorer35.{self.instrument}.{self.name}
print(endpoint.plan())          # yearly files, Store status, provider URLs
data = endpoint.load(missing="warn")
data.missing                    # years without data and why
data.plot()
""",
        )

    def _parts(self, selected: TimeRange) -> tuple[list[tuple[int, TimeRange]], list[MissingUnit]]:
        """Yearly parts inside the table's coverage and units for the rest."""

        table = self.table
        inside: list[tuple[int, TimeRange]] = []
        outside: list[MissingUnit] = []
        for year, part in _years(selected):
            start = max(part.start, table.start)
            stop = min(part.stop, table.stop)
            relative = table.relative(year)
            detail = f"Explorer 35 {table.key} covers {table.first} to {table.last}"
            if start >= stop:
                outside.append(MissingUnit(part, "outside_coverage", relative, detail))
                continue
            if part.start < start:
                outside.append(
                    MissingUnit(TimeRange(part.start, start), "outside_coverage", relative, detail)
                )
            if stop < part.stop:
                outside.append(
                    MissingUnit(TimeRange(stop, part.stop), "outside_coverage", relative, detail)
                )
            inside.append((year, TimeRange(start, stop)))
        return inside, outside

    def plan(
        self, time: TimeRange | None = None, *, download: DownloadMode | None = None
    ) -> LoadPlan:
        """Yearly files a ``load()`` over ``time`` reads and where they are now (no network)."""

        selected = self.mission._selected(time, self.dataset_id)
        files = self.mission.files
        inside, outside = self._parts(selected)
        planned = [
            PlannedFile(
                provider_path=unit.provider_path or "",
                status="unavailable",
                raw_path=files.raw_relative(unit.provider_path or ""),
                time=unit.time,
                note=unit.detail,
            )
            for unit in outside
        ]
        planned.extend(files.planned(self.table.relative(year), time=part) for year, part in inside)
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"table": self.table.key, "variable": self.name},
            download=self.mission._policy(download),
            notes=("Each yearly table is read whole and cropped to the selection.",),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Records whose time stamps fall in the half-open selection.

        Years without a table, and parts of the selection outside the coverage, are
        listed in ``result.availability`` with a reason.
        """

        import xarray as xr

        validate_missing_mode(missing)
        selected = self.mission._selected(time, self.dataset_id)
        policy = self.mission._policy(download)
        inside, units = self._parts(selected)
        chunks: list[tuple[np.ndarray, np.ndarray, np.ndarray | None]] = []
        paths: list[Path] = []
        for year, part in inside:
            relative = self.table.relative(year)
            resolved = self.mission.files.resolve(relative, download=policy)
            unit = resolved.missing_unit(part)
            if unit is not None or resolved.path is None:
                units.append(unit or MissingUnit(part, "not_in_archive", relative))
                continue
            times, values, quality = read_table(resolved.path, self.spec, part)
            paths.append(resolved.path)
            if times.size == 0:
                units.append(MissingUnit(part, "no_records", relative))
                continue
            chunks.append((times, values, quality))
        schema = self.spec.schema
        vector = "component" in schema.dims
        if chunks:
            times = np.concatenate([item[0] for item in chunks])
            values = np.concatenate([item[1] for item in chunks])
            quality = (
                np.concatenate([cast(np.ndarray, item[2]) for item in chunks])
                if self.spec.quality is not None
                else None
            )
        else:
            times = np.empty(0, dtype="datetime64[ns]")
            values = np.empty((0, len(self.spec.columns)) if vector else (0,))
            quality = np.empty(0) if self.spec.quality is not None else None
        data = xr.DataArray(values, dims=schema.dims, coords={"time": times}, name=schema.name)
        if vector:
            data = data.assign_coords(component=["x", "y", "z"])
        if quality is not None:
            data = data.assign_coords({QUALITY_COORD: ("time", quality)})
        data.attrs.update(units=schema.units, time_scale="UTC", source_table=self.table.title)
        if schema.time_reference:
            data.attrs["time_reference"] = schema.time_reference
        if schema.frame:
            data.attrs["frame"] = schema.frame
        if self.spec.note:
            data.attrs["conversion"] = self.spec.note
        availability = Availability(selected, tuple(units))
        availability.report(missing, label=self.dataset_id)
        return SopranArray(
            schema.name, selected, schema, tuple(paths), xr=data, availability=availability
        )


class Explorer35Instrument:
    """One instrument (or the orbit) of Explorer 35; variables are attributes."""

    def __init__(
        self, mission: Explorer35, name: str, title: str, fields: tuple[_Field, ...]
    ) -> None:
        self.mission = mission
        self.name = name
        self.title = title
        self._variables = {
            item.schema.name: Explorer35Variable(mission, name, item) for item in fields
        }
        self._schema = InstrumentSchema("explorer35", name, tuple(item.schema for item in fields))

    def __getattr__(self, name: str) -> Explorer35Variable:
        variables = self.__dict__.get("_variables", {})
        if name in variables:
            return cast(Explorer35Variable, variables[name])
        raise AttributeError(f"explorer35.{self.__dict__.get('name')} has no variable {name!r}")

    def __repr__(self) -> str:
        return f"<{type(self).__name__} explorer35.{self.name}>"

    def schema(self) -> InstrumentSchema:
        return self._schema

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"Explorer35.{self.name.upper()}",
            lines=tuple(
                f"{name}: {item.schema().description}" for name, item in self._variables.items()
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page(self.title, language).with_schema(self._schema)

    def example(self) -> GuidePage:
        first = next(iter(self._variables))
        return _example_page(
            f"{self.title} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("1967-10-01T00:00", "1967-10-02T00:00"))
data = view.explorer35.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, Explorer35Variable]:
        return dict(self._variables)


class Explorer35:
    """Explorer 35 lunar-orbit magnetometer, plasma probe and positions (NASA SPDF)."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "explorer35", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.mag = Explorer35Instrument(self, "mag", "Explorer 35 GSFC magnetometer", MAG_FIELDS)
        self.orbit = Explorer35Instrument(self, "orbit", "Explorer 35 orbit", ORBIT_FIELDS)
        self.plasma = Explorer35Instrument(
            self, "plasma", "Explorer 35 MIT plasma probe", PLASMA_FIELDS
        )

    @classmethod
    def from_view(cls, view: View) -> Explorer35:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def __repr__(self) -> str:
        return "<Explorer35 instruments=['mag', 'orbit', 'plasma']>"

    def instruments(self) -> tuple[Explorer35Instrument, ...]:
        return (self.mag, self.orbit, self.plasma)

    def instrument(self, name: str) -> Explorer35Instrument:
        for item in self.instruments():
            if item.name == name:
                return item
        raise AttributeError(
            f"explorer35 has no instrument {name!r}; available: mag, orbit, plasma"
        )

    def info(self) -> InfoPage:
        return InfoPage(
            title="Explorer 35",
            lines=(
                "mag: GSFC magnetometer 81.92-s field, GSE (1967-07-19 to 1972-02-23)",
                "orbit: spacecraft positions in SSE and GSE, km",
                "plasma: MIT Faraday cup 3-min solar wind parameters (1967-07-25 to 1968-07-03)",
                "source: NASA SPDF yearly ASCII tables",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page("Explorer 35", language)

    def example(self) -> GuidePage:
        return _example_page("Explorer 35 Example", _EXAMPLE)

    def endpoints(self) -> dict[str, Explorer35Variable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in self.instruments()
            for name, endpoint in instrument.variables().items()
        }

    def positions(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> Positions:
        """Spacecraft positions (selenocentric SSE, km) for cross-mission matching."""

        array = self.orbit.position_sse.load(time, download=download, missing=missing)
        return Positions.from_array(
            array, name="explorer35", definition="spacecraft", origin="MOON"
        )

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("1967-10-01", "1967-10-02")), '
                "or use spn.view(time=...).explorer35"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


__all__ = [
    "EARTH_RADIUS_KM",
    "EXPLORER35_MAG_SCHEMA",
    "EXPLORER35_ORBIT_SCHEMA",
    "EXPLORER35_PLASMA_SCHEMA",
    "Explorer35",
    "Explorer35Instrument",
    "Explorer35Variable",
    "read_table",
]
