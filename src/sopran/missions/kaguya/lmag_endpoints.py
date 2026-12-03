"""LMAG instrument (``kg.lmag``): daily magnetic-field files and the field-line connection.

DARTS keeps each day either in ``nominal/`` (``MAG_TSYYYYMMDD.dat``) or in
``optional/`` (``MAG_TSOPYYYYMMDD.dat``); a day is read from whichever exists.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

from sopran.core.availability import MissingMode, validate_missing_mode
from sopran.core.config import DownloadMode
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema
from sopran.core.time import TimeRange, day_windows
from sopran.missions.kaguya.archive import (
    Retrieval,
    RetrievalUnit,
    availability_is_final,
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
from sopran.missions.kaguya.endpoint import KaguyaInstrument, VariableEndpoint, bound_time
from sopran.missions.kaguya.files import format_kaguya_template, lmag_public_templates
from sopran.missions.kaguya.geometry import (
    MOON_MEAN_RADIUS_KM,
    KaguyaMagneticConnectionData,
    connection_schema,
    connection_variant_id,
    lmag_magnetic_connection,
    variant_metadata,
)
from sopran.missions.kaguya.guides import LMAG_DOC_PATH, example_page, read_guide
from sopran.missions.kaguya.lmag import KaguyaLmagData, read_lmag_public
from sopran.missions.kaguya.schema import KAGUYA_LMAG_SCHEMA

if TYPE_CHECKING:
    from sopran.missions.kaguya.mission import Kaguya


class LmagInstrument(KaguyaInstrument):
    """KAGUYA LMAG: 4 s magnetic field and spacecraft position, one file per day."""

    def __init__(self, mission: Kaguya, *, version: str = "1.0") -> None:
        self.version = version
        super().__init__(mission, "LMAG")
        self.magnetic_field: VariableEndpoint = self._variable("magnetic_field")
        self.b = self.magnetic_field
        self.magnetic_field_gse: VariableEndpoint = self._variable("magnetic_field_gse")
        self.bgse = self.magnetic_field_gse
        self.magnetic_field_magnitude: VariableEndpoint = self._variable("magnetic_field_magnitude")
        self.bmag = self.magnetic_field_magnitude
        self.magnetic_connection = LmagConnectionEndpoint(self)

    def _variable(self, name: str) -> VariableEndpoint:
        return VariableEndpoint(
            self, KAGUYA_LMAG_SCHEMA.variable(name), dataset_id=f"kaguya.lmag.{name}"
        )

    def endpoints(self) -> dict[str, VariableEndpoint | LmagConnectionEndpoint]:
        return {
            "magnetic_field": self.magnetic_field,
            "magnetic_field_gse": self.magnetic_field_gse,
            "magnetic_field_magnitude": self.magnetic_field_magnitude,
            "magnetic_connection": self.magnetic_connection,
        }

    def info(self) -> InfoPage:
        return InfoPage(
            title="KAGUYA.LMAG",
            lines=(
                "magnetic_field: KAGUYA LMAG magnetic field vector in MOON_ME",
                "magnetic_field_gse: KAGUYA LMAG magnetic field vector in GSE",
                "magnetic_field_magnitude: KAGUYA LMAG |B| time series",
                "magnetic_connection: straight field-line connection to a spherical Moon",
                "alias: b, bgse, bmag",
                "example: kg.lmag.magnetic_field.load(time)",
            ),
        )

    def schema(self) -> InstrumentSchema:
        return KAGUYA_LMAG_SCHEMA

    def guide(self, *, language: str = "ja") -> GuidePage:
        return read_guide(
            "README.md", title="KAGUYA LMAG", language=language, doc_path=LMAG_DOC_PATH
        ).with_schema(KAGUYA_LMAG_SCHEMA)

    def example(self) -> GuidePage:
        return example_page(
            "KAGUYA LMAG Example",
            """
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

b = kg.lmag.magnetic_field.load(time)
item = kg.lmag.magnetic_field.lines(time, components="xyz")
plot_result = spn.stack(item).plot()
""",
        )

    def retrieval_units(self, time: TimeRange) -> tuple[RetrievalUnit, ...]:
        templates = lmag_public_templates(version=self.version)
        return tuple(
            RetrievalUnit(
                window,
                tuple(
                    format_kaguya_template(template, date.fromisoformat(label))
                    for template in templates
                ),
            )
            for label, window in day_windows(time)
        )

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        time = bound_time(self.mission, time, "Kaguya.LMAG")
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=self.planned_files(time),
            parameters={"product_version": self.version},
            download=self.mission.download,
        )

    def read(self, retrieval: Retrieval) -> KaguyaLmagData:
        """Read the files of ``retrieval``; the result carries its availability."""

        data = read_lmag_public(retrieval.files, time=retrieval.requested)
        times = data.frame["time"].to_numpy(dtype=float)
        availability = retrieval.availability(
            (times * 1e9).astype("int64").astype("datetime64[ns]")
        )
        return replace(data, availability=availability)

    def load(  # type: ignore[override]
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> KaguyaLmagData:
        """LMAG files of ``time``; ``missing`` reports days without a file or records."""

        time = bound_time(self.mission, time, "Kaguya.LMAG")
        validate_missing_mode(missing)
        data = self.read(self.retrieve(time, download=download))
        if data.availability is not None:
            data.availability.report(missing, label=self.dataset_id, stacklevel=3)
        return data


class LmagConnectionEndpoint:
    """Straight field-line connection of KAGUYA to a spherical Moon, cached in the Store."""

    def __init__(self, instrument: LmagInstrument) -> None:
        self.instrument = instrument
        self.name = "magnetic_connection"
        self.dataset_id = "kaguya.lmag.magnetic_connection"

    def schema(self) -> InstrumentSchema:
        return connection_schema()

    def info(self) -> InfoPage:
        return InfoPage(
            title="KAGUYA.LMAG.magnetic_connection",
            lines=(
                "field_model: straight_local_field_line",
                "surface: sphere",
                "frame: MOON_ME",
                "plots: footpoint, altitude, incidence, distance",
                "example: kg.lmag.magnetic_connection.load(time, cache='use')",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return read_guide(
            "README.md",
            title="KAGUYA LMAG magnetic connection",
            language=language,
            doc_path=LMAG_DOC_PATH,
        ).with_schema(connection_schema())

    def example(self) -> GuidePage:
        return example_page(
            "KAGUYA LMAG magnetic_connection Example",
            """
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

connection = kg.lmag.magnetic_connection.load(time)
connection.plot(kind="footpoint")
""",
        )

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        time = bound_time(self.instrument.mission, time, "Kaguya.LMAG.magnetic_connection")
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=self.instrument.planned_files(time),
            parameters={"product_version": self.instrument.version},
            download=self.instrument.mission.download,
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        radius_km: float = MOON_MEAN_RADIUS_KM,
        direction: str = "both",
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> KaguyaMagneticConnectionData:
        """Connection over ``time``; cached by settings and the LMAG files' content."""

        time = bound_time(self.instrument.mission, time, "Kaguya.LMAG.magnetic_connection")
        validate_cache_mode(cache)
        validate_missing_mode(missing)
        if direction not in {"plus", "minus", "both"}:
            raise ValueError("direction must be 'plus', 'minus', or 'both'")
        store = self.instrument.mission.store
        retrieval = self.instrument.retrieve(time, download=download)
        variant_id = (
            connection_variant_id(
                radius_km=radius_km,
                direction=direction,  # type: ignore[arg-type]
                lmag_version=self.instrument.version,
            )
            + f"_in{input_digest(retrieval.files)}"
        )
        product: KaguyaMagneticConnectionData | None = None
        if cache == "use":
            record, retrieval = retrieval_cache(
                store,
                self.dataset_id,
                layer="features",
                variant_id=variant_id,
                time=time,
                retrieval=retrieval,
            )
            if record is not None:
                product = KaguyaMagneticConnectionData.from_polars(
                    read_cached_frame(record, self.dataset_id, time),
                    time_range=time,
                    files=dataset_source_paths(
                        store, record, provider_paths=self.instrument.provider_paths(time)
                    ),
                    radius_km=radius_km,
                    direction=direction,  # type: ignore[arg-type]
                )
        if product is None:
            data = self.instrument.read(retrieval)
            product = lmag_magnetic_connection(
                data,
                radius_km=radius_km,
                direction=direction,  # type: ignore[arg-type]
            )
            if (
                cache != "never"
                and data.availability is not None
                and availability_is_final(data.availability)
            ):
                store.write_parquet_dataset(
                    dataset_id=self.dataset_id,
                    variant_id=variant_id,
                    variant={
                        **variant_metadata(
                            radius_km=radius_km,
                            direction=direction,  # type: ignore[arg-type]
                            lmag_version=self.instrument.version,
                        ),
                        "lmag_files": input_identities(retrieval.files),
                    },
                    layer="features",
                    mission="kaguya",
                    instrument="lmag",
                    product="magnetic_connection",
                    schema=connection_schema(),
                    time_coverage=time,
                    frame=product.to_polars(),
                    source_files=tuple(str(path) for path in data.files),
                    source_datasets=("kaguya.lmag.magnetic_field", "kaguya.orbit.position"),
                    overwrite=True,
                    producer="sopran.kaguya.lmag.magnetic_connection",
                    managed=True,
                )
        availability = retrieval.availability(product.to_xarray()["time"].values)
        availability.report(missing, label=self.dataset_id, stacklevel=3)
        return replace(product, availability=availability)

    def plot(
        self,
        time: TimeRange | None = None,
        *,
        kind: Literal["footpoint", "altitude", "distance", "incidence"] = "footpoint",
        radius_km: float = MOON_MEAN_RADIUS_KM,
        direction: str = "both",
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> Any:
        return self.load(
            time,
            radius_km=radius_km,
            direction=direction,
            cache=cache,
            download=download,
            missing=missing,
        ).plot(kind=kind)


__all__ = ["LmagConnectionEndpoint", "LmagInstrument"]
