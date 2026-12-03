"""LRS instrument (``kg.lrs``): NPW daily and WFC two-hourly spectra, cached per variable.

NPW: ``sln-l-lrs-5-npw-spectrum-v1.0/YYYYMMDD/data/LRS_NPW_V010_YYYYMMDD.cdf``.
WFC: ``sln-l-lrs-4-wfc-spectrum-v1.0/YYYYMMDD/data/LRS_WFC_V010_YYYYMMDDhh0000.cdf``
for even hours ``hh``; DARTS has no file for some of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from sopran.core.availability import Availability, MissingMode, validate_missing_mode
from sopran.core.config import DownloadMode
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema
from sopran.core.time import TimeRange, day_windows
from sopran.missions.kaguya.archive import (
    Retrieval,
    RetrievalUnit,
    availability_is_final,
    plan_units,
    retrieve,
)
from sopran.missions.kaguya.cache import (
    CacheMode,
    dataset_source_paths,
    input_digest,
    input_identities,
    read_cached_frame,
    retrieval_cache,
    validate_cache_mode,
)
from sopran.missions.kaguya.endpoint import (
    KaguyaInstrument,
    VariableEndpoint,
    bound_time,
    report_array,
)
from sopran.missions.kaguya.files import format_kaguya_template, lrs_public_template
from sopran.missions.kaguya.guides import LRS_DOC_PATH, example_page, read_guide
from sopran.missions.kaguya.lrs import (
    LRS_KINDS,
    KaguyaLrsData,
    empty_lrs_data,
    lrs_array_from_polars,
    lrs_kind_for_variable,
    lrs_variables_for_kind,
    read_lrs_public,
)
from sopran.missions.kaguya.schema import KAGUYA_LRS_SCHEMA

if TYPE_CHECKING:
    from sopran.core.data import SopranArray
    from sopran.missions.kaguya.mission import Kaguya

# Variables derived with gain and band corrections are features; the rest are
# normalized copies of the CDF variables.
_FEATURE_VARIABLES = frozenset(
    {
        "wfc_gain",
        "wfc_ex_field",
        "wfc_ey_field",
        "wfc_ex_power_spectral_density",
        "wfc_ey_power_spectral_density",
        "wfc_xymode",
        "wfc_fband",
        "wfc_omode",
    }
)


def lrs_kinds(kind: str) -> tuple[str, ...]:
    normalized = kind.upper()
    if normalized == "ALL":
        return LRS_KINDS
    if normalized in LRS_KINDS:
        return (normalized,)
    raise ValueError("kind must be 'NPW', 'WFC', or 'all'")


@dataclass(frozen=True)
class LrsEndpointGroup:
    """Short names of one LRS kind: ``kg.lrs.npw.rx1``, ``kg.lrs.wfc.ex_db``."""

    def __init__(self, **endpoints: LrsVariableEndpoint) -> None:
        for name, endpoint in endpoints.items():
            object.__setattr__(self, name, endpoint)


class LrsVariableEndpoint(VariableEndpoint):
    """One LRS variable, cached in the Store by kind, version and the CDF files' content."""

    instrument: LrsInstrument

    def __init__(
        self,
        instrument: LrsInstrument,
        schema: Any,
        *,
        dataset_id: str,
        kind: str,
    ) -> None:
        super().__init__(instrument, schema, dataset_id=dataset_id)
        self.kind = kind

    def provider_paths(self, time: TimeRange) -> list[str]:
        return self.instrument.provider_paths(time, kind=self.kind)

    def _planned_files(self, time: TimeRange) -> tuple[PlannedFile, ...]:
        return self.instrument.planned_files(time, kind=self.kind)

    def _plan_parameters(self) -> dict[str, Any]:
        return {"kind": self.kind, "product_version": self.instrument.version}

    def cache_variant(self, files: Iterable[Path] = ()) -> dict[str, Any]:
        """Settings and inputs that change the cached array: kind, version, CDF files."""

        return {
            "source": "kaguya.lrs.darts_pds3",
            "kind": self.kind,
            "lrs_version": self.instrument.version,
            "lrs_files": input_identities(files),
        }

    def cache_variant_id(self, files: Iterable[Path] = ()) -> str:
        """Store variant of the cached array, e.g. ``wfc_v010_in<hash of the CDF files>``."""

        return f"{self.kind.lower()}_v{self.instrument.version}_in{input_digest(files)}"

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        cache: CacheMode = "use",
    ) -> SopranArray:
        time = bound_time(self.instrument.mission, time, self.label)
        validate_cache_mode(cache)
        validate_missing_mode(missing)
        store = self.instrument.mission.store
        retrieval = self.instrument.retrieve(time, download=download, kind=self.kind)
        layer = "features" if self.name in _FEATURE_VARIABLES else "normalized"
        variant_id = self.cache_variant_id(retrieval.files)
        variant = self.cache_variant(retrieval.files)
        product: SopranArray | None = None
        if cache == "use":
            record, retrieval = retrieval_cache(
                store,
                self.dataset_id,
                layer=layer,
                variant_id=variant_id,
                time=time,
                retrieval=retrieval,
            )
            if record is not None:
                parameters = record.manifest().get("parameters") or {}
                product = lrs_array_from_polars(
                    read_cached_frame(record, self.dataset_id, time),
                    schema=self._schema,
                    time_range=time,
                    files=dataset_source_paths(
                        store, record, provider_paths=self.provider_paths(time)
                    ),
                    coordinates=parameters.get("coordinates") or {},
                    attrs=parameters.get("attrs") or {},
                )
        if product is None:
            product = getattr(self.instrument.read(retrieval, kind=self.kind), self.name)
            availability = _array_availability(retrieval, product)
            if cache != "never" and availability_is_final(availability):
                _write_cache(self, product, layer=layer, variant_id=variant_id, variant=variant)
        product = replace(product, availability=_array_availability(retrieval, product))
        return report_array(product, missing, label=self.dataset_id)


class LrsInstrument(KaguyaInstrument):
    """KAGUYA LRS plasma-wave spectra (NPW and WFC-H)."""

    npw_rx1: LrsVariableEndpoint
    npw_rx2: LrsVariableEndpoint
    npw_mode: LrsVariableEndpoint
    wfc_ex_db: LrsVariableEndpoint
    wfc_ey_db: LrsVariableEndpoint
    wfc_gain: LrsVariableEndpoint
    wfc_mode: LrsVariableEndpoint
    wfc_ex_field: LrsVariableEndpoint
    wfc_ey_field: LrsVariableEndpoint
    wfc_ex_power_spectral_density: LrsVariableEndpoint
    wfc_ey_power_spectral_density: LrsVariableEndpoint
    wfc_ex_power: LrsVariableEndpoint
    wfc_ey_power: LrsVariableEndpoint
    wfc_xymode: LrsVariableEndpoint
    wfc_fband: LrsVariableEndpoint
    wfc_omode: LrsVariableEndpoint
    wfc_pdc_ti: LrsVariableEndpoint
    wfc_pdc_ti_words: LrsVariableEndpoint
    wfc_postgap: LrsVariableEndpoint
    npw: LrsEndpointGroup
    wfc: LrsEndpointGroup

    def __init__(self, mission: Kaguya, *, version: str = "010") -> None:
        self.version = version
        super().__init__(mission, "LRS")
        for variable in KAGUYA_LRS_SCHEMA.variables:
            setattr(self, variable.name, self._variable(variable.name))
        self.wfc_ex_power = self.wfc_ex_power_spectral_density
        self.wfc_ey_power = self.wfc_ey_power_spectral_density
        self.npw = LrsEndpointGroup(rx1=self.npw_rx1, rx2=self.npw_rx2, mode=self.npw_mode)
        self.wfc = LrsEndpointGroup(
            ex_db=self.wfc_ex_db,
            ey_db=self.wfc_ey_db,
            gain=self.wfc_gain,
            mode=self.wfc_mode,
            ex_field=self.wfc_ex_field,
            ey_field=self.wfc_ey_field,
            ex_power_spectral_density=self.wfc_ex_power_spectral_density,
            ey_power_spectral_density=self.wfc_ey_power_spectral_density,
            ex_power=self.wfc_ex_power_spectral_density,
            ey_power=self.wfc_ey_power_spectral_density,
            xymode=self.wfc_xymode,
            fband=self.wfc_fband,
            omode=self.wfc_omode,
            pdc_ti=self.wfc_pdc_ti,
            pdc_ti_words=self.wfc_pdc_ti_words,
            postgap=self.wfc_postgap,
        )

    def _variable(self, name: str) -> LrsVariableEndpoint:
        return LrsVariableEndpoint(
            self,
            KAGUYA_LRS_SCHEMA.variable(name),
            dataset_id=f"kaguya.lrs.{name}",
            kind=lrs_kind_for_variable(name),
        )

    def endpoints(self) -> dict[str, LrsVariableEndpoint]:
        return {
            variable.name: getattr(self, variable.name) for variable in KAGUYA_LRS_SCHEMA.variables
        }

    def info(self) -> InfoPage:
        return InfoPage(
            title="KAGUYA.LRS",
            lines=tuple(
                f"{variable.name}: {variable.description}"
                for variable in KAGUYA_LRS_SCHEMA.variables
            ),
        )

    def schema(self) -> InstrumentSchema:
        return KAGUYA_LRS_SCHEMA

    def guide(self, *, language: str = "ja") -> GuidePage:
        return read_guide(
            "README.md", title="KAGUYA LRS", language=language, doc_path=LRS_DOC_PATH
        ).with_schema(KAGUYA_LRS_SCHEMA)

    def example(self) -> GuidePage:
        return example_page(
            "KAGUYA LRS Example",
            """
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-04-01")

ey = kg.lrs.wfc_ey_power_spectral_density.load(time)
item = ey.spectrogram(y="frequency", log_color=True)
plot_result = spn.stack(item).plot()
""",
        )

    def retrieval_units(self, time: TimeRange, *, kind: str = "all") -> tuple[RetrievalUnit, ...]:
        units: list[RetrievalUnit] = []
        for lrs_kind in lrs_kinds(kind):
            template, _resolution, _even_hours = lrs_public_template(lrs_kind, version=self.version)
            if lrs_kind == "NPW":
                units.extend(
                    RetrievalUnit(
                        window, (format_kaguya_template(template, date.fromisoformat(label)),)
                    )
                    for label, window in day_windows(time)
                )
            else:
                units.extend(_two_hour_units(template, time))
        return tuple(units)

    def provider_paths(self, time: TimeRange, *, kind: str = "all") -> list[str]:
        return [path for unit in self.retrieval_units(time, kind=kind) for path in unit.candidates]

    def planned_files(self, time: TimeRange, *, kind: str = "all") -> tuple[PlannedFile, ...]:
        return plan_units(self.mission.archive, self.retrieval_units(time, kind=kind))

    def retrieve(
        self,
        time: TimeRange,
        *,
        download: DownloadMode | None = None,
        kind: str = "all",
    ) -> Retrieval:
        return retrieve(
            self.mission.archive,
            time,
            self.retrieval_units(time, kind=kind),
            download=self.mission.download_mode(download),
        )

    def plan(self, time: TimeRange | None = None, *, kind: str = "all") -> LoadPlan:
        time = bound_time(self.mission, time, "Kaguya.LRS")
        return LoadPlan(
            dataset_id=f"kaguya.lrs.{kind.lower()}",
            time=time,
            files=self.planned_files(time, kind=kind),
            parameters={"kind": kind, "product_version": self.version},
            download=self.mission.download,
        )

    def read(self, retrieval: Retrieval, *, kind: str = "all") -> KaguyaLrsData:
        """Read the CDF files of ``retrieval``; the result carries its availability."""

        if not retrieval.files:
            data = empty_lrs_data(retrieval.requested, kind=kind)
        else:
            data = read_lrs_public(retrieval.files, time=retrieval.requested)
        availability = Availability(retrieval.requested)
        for lrs_kind in lrs_kinds(kind):
            part = Retrieval(
                retrieval.requested,
                tuple(item for item in retrieval.found if _kind_of(item.provider_path) == lrs_kind),
                tuple(
                    unit
                    for unit in retrieval.missing
                    if _kind_of(unit.provider_path or "") == lrs_kind
                ),
            )
            availability = availability.merge(part.availability(_kind_times(data, lrs_kind)))
        return replace(data, availability=availability)

    def load(  # type: ignore[override]
        self,
        time: TimeRange | None = None,
        *,
        kind: str = "all",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> KaguyaLrsData:
        """LRS files of ``time``; ``missing`` reports files absent or without records."""

        time = bound_time(self.mission, time, "Kaguya.LRS")
        validate_missing_mode(missing)
        data = self.read(self.retrieve(time, download=download, kind=kind), kind=kind)
        if data.availability is not None:
            data.availability.report(missing, label=f"kaguya.lrs.{kind.lower()}", stacklevel=3)
        return data


def _two_hour_units(template: str, time: TimeRange) -> list[RetrievalUnit]:
    start = time.start.replace(minute=0, second=0, microsecond=0)
    if start.hour % 2:
        start -= timedelta(hours=1)
    units = []
    current = start
    while current < time.stop:
        stop = current + timedelta(hours=2)
        window = TimeRange(max(current, time.start), min(stop, time.stop))
        units.append(RetrievalUnit(window, (format_kaguya_template(template, current),)))
        current = stop
    return units


def _kind_of(provider_path: str) -> str:
    return "NPW" if "-npw-" in provider_path else "WFC"


def _kind_times(data: KaguyaLrsData, kind: str) -> np.ndarray:
    for name in lrs_variables_for_kind(kind):
        array = data.arrays.get(name)
        if array is not None and "time" in array.coords:
            return np.asarray(array.coords["time"].values, dtype="datetime64[ns]")
    return np.asarray([], dtype="datetime64[ns]")


def _array_availability(retrieval: Retrieval, product: SopranArray) -> Availability:
    array = product.to_xarray()
    times = array.coords["time"].values if "time" in array.coords else ()
    return retrieval.availability(times)


def _write_cache(
    endpoint: LrsVariableEndpoint,
    product: SopranArray,
    *,
    layer: str,
    variant_id: str,
    variant: dict[str, Any],
) -> None:
    array = product.to_xarray()
    layout: Literal["array", "long"] = "array" if len(tuple(array.dims)) > 1 else "long"
    endpoint.instrument.mission.store.write_parquet_dataset(
        dataset_id=endpoint.dataset_id,
        layer=layer,
        variant_id=variant_id,
        variant=variant,
        mission="kaguya",
        instrument="lrs",
        product=endpoint.name,
        schema=KAGUYA_LRS_SCHEMA,
        time_coverage=product.time,
        frame=product.to_polars(layout=layout, max_rows=None, allow_large=True),
        source_files=tuple(str(path) for path in product.files),
        source_datasets=("kaguya.lrs.raw",),
        overwrite=True,
        producer=f"sopran.kaguya.lrs.{endpoint.name}",
        managed=True,
        parameters={
            "kind": endpoint.kind,
            "coordinates": _cache_coordinates(array),
            "attrs": _jsonable(dict(array.attrs)),
        },
    )


def _cache_coordinates(array: Any) -> dict[str, object]:
    coordinates = getattr(array, "coords", {})
    metadata: dict[str, object] = {}
    if "frequency" in coordinates:
        coordinate = coordinates["frequency"]
        metadata["frequency"] = coordinate.values.tolist()
        units = getattr(coordinate, "attrs", {}).get("units")
        if units is not None:
            metadata["frequency_units"] = str(units)
    if "pdc_word" in coordinates:
        metadata["pdc_word"] = coordinates["pdc_word"].values.tolist()
    return metadata


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return _jsonable(tolist())
    return str(value)


__all__ = ["LrsEndpointGroup", "LrsInstrument", "LrsVariableEndpoint", "lrs_kinds"]
