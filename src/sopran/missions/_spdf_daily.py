"""Shared reader for missions served as versioned daily CDF files by NASA SPDF.

A mission module describes its products, instruments and variables with the
specification types below and subclasses :class:`SpdfDailyMission`. The classes
here supply the exploration contract (``info``, ``guide``, ``example``,
``schema``, ``plan``, ``load``) the same way the ACE and Wind readers do:

- records keep the provider's time stamps and are selected on the half-open range;
- CDF fill values become NaN, observed zeros stay zero;
- a product's quality variable, when it has one, is kept as the ``data_quality``
  coordinate without filtering;
- days without data are reported in ``availability`` with a reason.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, cast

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
from sopran.core.schema import InstrumentSchema, TimeReference, VariableSchema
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

_LANGUAGES = ("ja", "en")
_DAY_IN_NAME = re.compile(r"_(\d{4})(\d{2})(\d{2})_v\d+\.cdf$")
QUALITY_COORD = "data_quality"


@dataclass(frozen=True)
class SpdfProduct:
    """One SPDF dataset stored as ``<directory>/<year>/<dataset>_<yyyymmdd>_v<NN>.cdf``."""

    #: File-name prefix and CDAWeb dataset ID in lower case, such as ``"dscovr_h0_mag"``.
    dataset: str
    #: Directory below the mission's base URL, such as ``"h0/mag"``.
    directory: str
    #: First day that may hold data. Days before it are reported as ``outside_coverage``.
    #: ``None`` when only the archive listing decides (``not_in_archive``).
    coverage_start: str | None = None
    #: CDF variable kept as the ``data_quality`` coordinate of every variable of the product.
    quality_variable: str | None = None

    @property
    def dataset_id(self) -> str:
        return self.dataset.upper()


@dataclass(frozen=True)
class SpdfField:
    """One endpoint: a CDF variable of a product, described by its schema."""

    schema: VariableSchema
    cdf_name: str
    product: SpdfProduct
    #: Labels of the ``component`` coordinate for vector variables.
    components: tuple[str, ...] = ("x", "y", "z")

    @property
    def name(self) -> str:
        return self.schema.name


@dataclass(frozen=True)
class SpdfInstrumentSpec:
    name: str
    title: str
    fields: tuple[SpdfField, ...]
    #: One-line summary shown by the mission's ``info()``.
    summary: str = ""


@dataclass(frozen=True)
class SpdfMissionSpec:
    #: Source name used by ``spn.<name>`` and dataset IDs (``"<name>.<instrument>.<variable>"``).
    name: str
    title: str
    base_url: str
    #: Page path of the public documentation, such as ``"data/dscovr/"``.
    docs_path: str
    #: Optional-dependency extra named in error messages.
    extra: str
    #: Guide text per language; ``{url}`` is replaced by the public documentation URL.
    guides: Mapping[str, str]
    instruments: tuple[SpdfInstrumentSpec, ...]
    #: Start and stop of the period used by ``example()``.
    example_period: tuple[str, str]
    provider: str = "nasa-spdf"
    schemas: dict[str, InstrumentSchema] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        schemas = {
            spec.name: InstrumentSchema(
                self.name, spec.name, tuple(item.schema for item in spec.fields)
            )
            for spec in self.instruments
        }
        object.__setattr__(self, "schemas", schemas)

    def schema(self, instrument: str) -> InstrumentSchema:
        return self.schemas[instrument]


def spdf_variable(
    name: str,
    dims: tuple[str, ...],
    units: str,
    description: str,
    *,
    time_reference: TimeReference | None,
    integration_seconds: float | None = None,
    frame: str | None = None,
    quality: bool = False,
    log_scale: bool = False,
) -> VariableSchema:
    """Schema of a variable read from an SPDF daily CDF (UTC time stamps)."""

    return VariableSchema(
        name,
        dims,
        units,
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference=time_reference,
        integration_seconds=integration_seconds,
        quality=QUALITY_COORD if quality else None,
        log_scale=log_scale,
    )


def _guide_page(spec: SpdfMissionSpec, title: str, language: str) -> GuidePage:
    if language not in _LANGUAGES:
        raise ValueError(f"{spec.title} guide language is not available: {language}")
    urls = public_doc_urls(spec.docs_path)
    pages = {lang: spec.guides[lang].format(url=urls[lang]) for lang in _LANGUAGES}
    return GuidePage(
        title=title,
        markdown=pages[language],
        source=f"sopran.missions.{spec.name}",
        url=urls[language],
        urls=urls,
        language=language,
        available_languages=_LANGUAGES,
        translations={lang: text for lang, text in pages.items() if lang != language},
    )


def _example_page(spec: SpdfMissionSpec, title: str, code: str) -> GuidePage:
    return GuidePage(
        title=title,
        markdown=f"# {title}\n\n```python\n{code.strip()}\n```\n",
        source=f"sopran.missions.{spec.name}.examples",
    )


class SpdfVariable:
    """One variable read from the daily SPDF CDF files of a product."""

    def __init__(self, mission: SpdfDailyMission, instrument: str, spec: SpdfField) -> None:
        self.mission = mission
        self.instrument = instrument
        self.spec = spec

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def definition(self) -> VariableSchema:
        return self.spec.schema

    @property
    def product(self) -> SpdfProduct:
        return self.spec.product

    @property
    def cdf_name(self) -> str:
        return self.spec.cdf_name

    @property
    def dataset_id(self) -> str:
        return f"{self.mission.spec.name}.{self.instrument}.{self.name}"

    def __repr__(self) -> str:
        return (
            f"<{type(self).__name__} {self.dataset_id} ({self.product.dataset_id} {self.cdf_name})>"
        )

    def schema(self) -> VariableSchema:
        return self.definition

    def info(self) -> InfoPage:
        schema = self.definition
        product = self.product
        coverage = f"from {product.coverage_start}" if product.coverage_start else "see plan()"
        return InfoPage(
            title=self.dataset_id,
            lines=(
                f"description: {schema.description}",
                f"dims: {', '.join(schema.dims)}",
                f"units: {schema.units}",
                f"frame: {schema.frame or 'none'}",
                f"time: {schema.time_label()}",
                f"quality: {schema.quality or 'none'}",
                f"source: NASA SPDF {product.dataset_id} variable {self.cdf_name}",
                f"coverage: {coverage}",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.instrument(self.instrument).guide(language=language)

    def example(self) -> GuidePage:
        spec = self.mission.spec
        start, stop = spec.example_period
        return _example_page(
            spec,
            f"{spec.title} {self.instrument.upper()} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("{start}", "{stop}"))
endpoint = view.{spec.name}.{self.instrument}.{self.name}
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
        product = self.product
        files = self.mission.files
        inside, outside = _coverage(selected, product)
        planned = [_unavailable(files, product, unit) for unit in outside]
        if inside is not None:
            planned.extend(daily_cdf_plan(files, product.directory, product.dataset, inside))
        years = sorted({label[:4] for label in (inside.days() if inside is not None else ())})
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=selected,
            files=tuple(planned),
            parameters={"provider_dataset": product.dataset_id, "variable": self.cdf_name},
            download=self.mission._policy(download),
            remote_directories=tuple(
                f"{self.mission.spec.base_url}{product.directory}/{year}/" for year in years
            ),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Load the native records whose time stamps fall in the half-open selection.

        Days without data are listed in ``result.availability`` with a reason;
        ``missing="warn"`` warns and ``missing="error"`` raises for them.
        """

        validate_missing_mode(missing)
        selected = self.mission._selected(time, self.dataset_id)
        policy = self.mission._policy(download)
        arrays, paths, units = _read_days(
            self.mission.files, self.product, selected, policy, self._array
        )
        data = select_cdf_interval(arrays, selected) if arrays else self._array(None)
        schema = self.definition
        data.name = schema.name
        data.attrs.update(
            units=schema.units,
            dataset_id=self.product.dataset_id,
            source_variable=self.cdf_name,
            time_scale="UTC",
        )
        if schema.time_reference:
            data.attrs["time_reference"] = schema.time_reference
        if schema.frame:
            data.attrs["frame"] = schema.frame
        availability = Availability(selected, units)
        availability.report(missing, label=f"{self.dataset_id} ({self.product.dataset_id})")
        return SopranArray(
            schema.name,
            selected,
            schema,
            tuple(paths),
            xr=data,
            availability=availability,
        )

    def _array(self, path: Path | None) -> xr.DataArray:
        import xarray as xr

        dims = self.definition.dims
        vector = "component" in dims
        width = len(self.spec.components)
        quality_name = self.product.quality_variable
        times = np.empty(0, dtype="datetime64[ns]")
        values = np.empty((0, width) if vector else (0,))
        quality = np.empty(0)
        if path is not None:
            cdf = open_cdf(path, extra=self.mission.spec.extra)
            try:
                epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
            except Exception as exc:  # cdflib raises several types for absent variables.
                raise DecodeError(f"Missing variable {self.cdf_name} in {path}") from exc
            if not isinstance(epoch, str):
                raise DecodeError(f"Missing epoch dependency for {self.cdf_name} in {path}")
            times = cdf_epoch(cdf, epoch)
            values = cdf_values(cdf, self.cdf_name, rows=times.size)
            expected = (times.size, width) if vector else (times.size,)
            if values.shape != expected:
                raise DecodeError(f"Unexpected shape {values.shape} for {self.cdf_name} in {path}")
            if quality_name is not None:
                quality = cdf_values(cdf, quality_name, rows=times.size)
        data = xr.DataArray(values, dims=dims, coords={"time": times})
        if vector:
            data = data.assign_coords(component=list(self.spec.components))
        if quality_name is not None:
            data = data.assign_coords(
                {QUALITY_COORD: ("time", quality, {"source_variable": quality_name})}
            )
        return data


class SpdfInstrument:
    """Instrument of an SPDF mission; its variables are attributes named after the schema."""

    def __init__(self, mission: SpdfDailyMission, spec: SpdfInstrumentSpec) -> None:
        self.mission = mission
        self.spec = spec
        self.name = spec.name
        self.title = spec.title
        for item in spec.fields:
            setattr(self, item.name, SpdfVariable(mission, spec.name, item))

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.mission.spec.name}.{self.name}>"

    def schema(self) -> InstrumentSchema:
        return self.mission.spec.schema(self.name)

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"{self.mission.spec.title}.{self.name.upper()}",
            lines=tuple(f"{item.name}: {item.schema.description}" for item in self.spec.fields),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page(self.mission.spec, self.title, language).with_schema(self.schema())

    def example(self) -> GuidePage:
        spec = self.mission.spec
        start, stop = spec.example_period
        first = self.spec.fields[0].name
        return _example_page(
            spec,
            f"{self.title} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("{start}", "{stop}"))
data = view.{spec.name}.{self.name}.{first}.load()
data.plot()
""",
        )

    def variables(self) -> dict[str, SpdfVariable]:
        return {
            item.name: cast(SpdfVariable, getattr(self, item.name)) for item in self.spec.fields
        }


class SpdfDailyMission:
    """Base of missions read from SPDF daily CDF files; subclasses set :attr:`spec`."""

    spec: ClassVar[SpdfMissionSpec]
    #: Instrument class per instrument name, for typed attributes in subclasses.
    instrument_types: ClassVar[Mapping[str, type[SpdfInstrument]]] = {}
    #: Example code shown by the mission's ``example()``.
    example_code: ClassVar[str] = ""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        spec = self.spec
        self.files = ArchiveFiles(store or Store(), spec.name, spec.provider, spec.base_url)
        self.download = resolve_download_mode(download)
        self.time = time
        self._instruments: dict[str, SpdfInstrument] = {}
        for item in spec.instruments:
            instrument = self.instrument_types.get(item.name, SpdfInstrument)(self, item)
            self._instruments[item.name] = instrument
            setattr(self, item.name, instrument)

    @classmethod
    def from_view(cls, view: View) -> SpdfDailyMission:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def __repr__(self) -> str:
        return f"<{type(self).__name__} instruments={list(self._instruments)}>"

    def instrument(self, name: str) -> SpdfInstrument:
        try:
            return self._instruments[name]
        except KeyError:
            raise AttributeError(
                f"{self.spec.name} has no instrument {name!r}; "
                f"available: {', '.join(self._instruments)}"
            ) from None

    def info(self) -> InfoPage:
        lines = [f"{item.name}: {item.summary}" for item in self.spec.instruments]
        lines.append("source: NASA SPDF daily CDF files")
        return InfoPage(title=self.spec.title, lines=tuple(lines))

    def guide(self, *, language: str = "ja") -> GuidePage:
        return _guide_page(self.spec, self.spec.title, language)

    def example(self) -> GuidePage:
        return _example_page(self.spec, f"{self.spec.title} Example", self.example_code)

    def endpoints(self) -> dict[str, SpdfVariable]:
        return {
            f"{instrument.name}.{name}": endpoint
            for instrument in self._instruments.values()
            for name, endpoint in instrument.variables().items()
        }

    def _selected(self, time: TimeRange | None, dataset_id: str) -> TimeRange:
        selected = time if time is not None else self.time
        if selected is None:
            raise ValueError(
                f"{dataset_id} requires a time range. Pass one, as in "
                f'{dataset_id}.load(spn.period("2016-08-01", "2016-08-02")), '
                f"or use spn.view(time=...).{self.spec.name}"
            )
        return selected

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)


def _coverage(
    selected: TimeRange, product: SpdfProduct
) -> tuple[TimeRange | None, tuple[MissingUnit, ...]]:
    """Part of ``selected`` inside the product's coverage and the days before it."""

    first = product.coverage_start
    if first is None:
        return selected, ()
    start = day(first).start
    outside = tuple(
        MissingUnit(day(label), "outside_coverage", detail=f"{product.dataset_id} starts {first}")
        for label in selected.days()
        if label < first
    )
    if selected.stop <= start:
        return None, outside
    return (selected if selected.start >= start else TimeRange(start, selected.stop)), outside


def _unavailable(files: ArchiveFiles, product: SpdfProduct, unit: MissingUnit) -> PlannedFile:
    assert unit.time is not None
    folder, _stem, display = daily_cdf_relative(
        product.directory, product.dataset, unit.time.start.date().isoformat()
    )
    relative = f"{folder}/{display}"
    return PlannedFile(
        provider_path=relative,
        status="unavailable",
        raw_path=files.raw_relative(relative),
        time=unit.time,
        note=unit.detail,
    )


def _read_days(
    files: ArchiveFiles,
    product: SpdfProduct,
    selected: TimeRange,
    policy: DownloadMode,
    read: Callable[[Path], xr.DataArray],
) -> tuple[list[xr.DataArray], list[Path], tuple[MissingUnit, ...]]:
    """Read every daily file of ``selected`` and the missing days with reasons."""

    inside, outside = _coverage(selected, product)
    units = list(outside)
    arrays: list[xr.DataArray] = []
    paths: list[Path] = []
    if inside is not None:
        found, absent = daily_cdf_paths(files, product.directory, product.dataset, inside, policy)
        units.extend(absent)
        for path in found:
            array = read(path)
            arrays.append(array)
            paths.append(path)
            unit = _no_records(array, path, inside, product.directory)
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


__all__ = [
    "QUALITY_COORD",
    "SpdfDailyMission",
    "SpdfField",
    "SpdfInstrument",
    "SpdfInstrumentSpec",
    "SpdfMissionSpec",
    "SpdfProduct",
    "SpdfVariable",
    "spdf_variable",
]
