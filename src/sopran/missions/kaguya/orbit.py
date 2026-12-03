"""KAGUYA orbit geometry (``kg.orbit``) computed from the LMAG time-series files.

Position, radial distance, altitude, subpoint and solar zenith angle share the
LMAG time stamps. Results are cached in the Store by the settings that change
them, the LMAG files' content and (for ``sza``) the SPICE kernels' content.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sopran.core.availability import MissingMode, validate_missing_mode
from sopran.core.config import DownloadMode
from sopran.core.errors import DatasetNotFoundError
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.time import TimeRange
from sopran.frames.kernels import moon_spice_kernel_plan, moon_spice_kernels
from sopran.missions.kaguya.archive import availability_is_final
from sopran.missions.kaguya.cache import (
    CacheMode,
    dataset_source_paths,
    input_digest,
    input_identities,
    read_cached_frame,
    retrieval_cache,
    validate_cache_mode,
)
from sopran.missions.kaguya.endpoint import bound_time, report_array
from sopran.missions.kaguya.geometry import (
    MOON_MEAN_RADIUS_KM,
    array_from_polars,
    lmag_altitude,
    lmag_position,
    lmag_position_gse,
    lmag_radial_distance,
    lmag_subpoint,
    lmag_sza,
    orbit_variant_id,
    variant_metadata,
)
from sopran.missions.kaguya.guides import LMAG_DOC_PATH, example_page, read_guide
from sopran.missions.kaguya.schema import KAGUYA_ORBIT_SCHEMA

if TYPE_CHECKING:
    from sopran.core.data import SopranArray
    from sopran.core.plotting import PlotItem, PlotResult
    from sopran.missions.kaguya.lmag import KaguyaLmagData
    from sopran.missions.kaguya.mission import Kaguya

GeometryCompute = Callable[..., "SopranArray"]


class OrbitInstrument:
    """Spacecraft geometry from the LMAG files: ``kg.orbit.altitude``, ``kg.orbit.sza``, ..."""

    def __init__(self, mission: Kaguya) -> None:
        self.mission = mission
        self.name = "orbit"
        self.position = GeometryArrayEndpoint(
            self, "position", compute=lambda data, **_: lmag_position(data)
        )
        self.position_gse = GeometryArrayEndpoint(
            self, "position_gse", compute=lambda data, **_: lmag_position_gse(data)
        )
        self.radial_distance = GeometryArrayEndpoint(
            self, "radial_distance", compute=lambda data, **_: lmag_radial_distance(data)
        )
        self.altitude = GeometryArrayEndpoint(
            self,
            "altitude",
            compute=lambda data, *, radius_km, **_: lmag_altitude(data, radius_km=radius_km),
        )
        self.subpoint = GeometryArrayEndpoint(
            self, "subpoint", compute=lambda data, **_: lmag_subpoint(data)
        )
        self.sza = GeometryArrayEndpoint(
            self,
            "sza",
            compute=lambda data, *, sun_vector, sun_frame, context, backend, spice_kernels, **_: (
                lmag_sza(
                    data,
                    sun_vector=sun_vector,
                    sun_frame=sun_frame,
                    context=context,
                    backend=backend,
                    spice_kernels=spice_kernels,
                )
            ),
        )

    def endpoints(self) -> dict[str, GeometryArrayEndpoint]:
        return {
            name: getattr(self, name)
            for name in (
                "position",
                "position_gse",
                "radial_distance",
                "altitude",
                "subpoint",
                "sza",
            )
        }

    def info(self) -> InfoPage:
        return InfoPage(
            title="KAGUYA.orbit",
            lines=tuple(
                f"{variable.name}: {variable.description}"
                for variable in KAGUYA_ORBIT_SCHEMA.variables
            ),
        )

    def schema(self) -> InstrumentSchema:
        return KAGUYA_ORBIT_SCHEMA

    def guide(self, *, language: str = "ja") -> GuidePage:
        return read_guide(
            "README.md", title="KAGUYA orbit", language=language, doc_path=LMAG_DOC_PATH
        ).with_schema(KAGUYA_ORBIT_SCHEMA)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        return example_page(
            "KAGUYA orbit Example",
            """
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

altitude = kg.orbit.altitude.load(time)
sza = kg.orbit.sza.load(time)
plot_result = spn.stack(altitude.line(), sza.line()).plot()
""",
        )


class GeometryArrayEndpoint:
    """One orbit product computed from the LMAG files and cached in the Store."""

    def __init__(self, orbit: OrbitInstrument, name: str, *, compute: GeometryCompute) -> None:
        self.instrument = orbit
        self._schema = KAGUYA_ORBIT_SCHEMA.variable(name)
        self.name = name
        self.dataset_id = f"kaguya.orbit.{name}"
        self._compute = compute

    @property
    def label(self) -> str:
        return f"Kaguya.orbit.{self.name}"

    def schema(self) -> VariableSchema:
        return self._schema

    def info(self) -> InfoPage:
        return InfoPage(
            title=f"KAGUYA.orbit.{self.name}",
            lines=(
                f"description: {self._schema.description}",
                f"dims: {self._schema.dims}",
                f"units: {self._schema.units}",
                f"frame: {self._schema.frame}",
                "source: KAGUYA LMAG time-series files",
                f"example: kg.orbit.{self.name}.load(time)",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.instrument.guide(language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def example(self) -> GuidePage:
        plot = "lines" if "component" in self._schema.dims else "line"
        return example_page(
            f"KAGUYA orbit {self.name} Example",
            f"""
import sopran as spn

kg = spn.Kaguya()
time = spn.day("2008-01-01")

{self.name} = kg.orbit.{self.name}.load(time)
plot_result = spn.stack(kg.orbit.{self.name}.{plot}(time)).plot()
""",
        )

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        """LMAG files (and, for ``sza``, the generic lunar SPICE kernels) a load reads."""

        time = bound_time(self.instrument.mission, time, self.label)
        mission = self.instrument.mission
        files = mission.lmag.planned_files(time)
        notes: tuple[str, ...] = ()
        if self.name == "sza":
            files = (*files, *moon_spice_kernel_plan(mission.store))
            notes = ("SPICE kernels are not read when sun_vector= is given",)
        return LoadPlan(
            dataset_id=self.dataset_id,
            time=time,
            files=files,
            parameters={"lmag_version": mission.lmag.version},
            download=mission.download,
            notes=notes,
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        radius_km: float = MOON_MEAN_RADIUS_KM,
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        frame: str | None = None,
        sun_vector: Any | None = None,
        sun_frame: str = "MOON_ME",
        spice_kernels: tuple[str | Path, ...] = (),
        context: Any | None = None,
        backend: str | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Compute (or read from the cache) the product over ``time``.

        ``frame`` transforms position vectors after the cache. Without ``sun_vector``
        or kernels, ``sza`` uses the NAIF generic lunar kernels, retrieved per
        ``download``.
        """

        time = bound_time(self.instrument.mission, time, self.label)
        validate_cache_mode(cache)
        validate_missing_mode(missing)
        mission = self.instrument.mission
        view = mission.view
        if view is not None:
            if context is None:
                context = view.context
            if not spice_kernels and view.context.spice_kernels:
                spice_kernels = tuple(Path(path).as_posix() for path in view.context.spice_kernels)
        policy = mission.download_mode(download)
        spice_kernels = self._default_spice_kernels(
            sun_vector=sun_vector, spice_kernels=spice_kernels, context=context, download=policy
        )
        lmag = mission.lmag
        retrieval = lmag.retrieve(time, download=policy)
        uses_kernels = self.name == "sza" and sun_vector is None
        variant_id = (
            orbit_variant_id(
                self.name,
                radius_km=radius_km,
                sun_vector=sun_vector,
                sun_frame=sun_frame,
                context=context,
                backend=backend,
                spice_kernels=spice_kernels,
                lmag_version=lmag.version,
            )
            + f"_in{input_digest(retrieval.files)}"
        )
        store = mission.store
        product: SopranArray | None = None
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
                # The LMAG files of the period; SPICE kernels are identified by the variant.
                product = array_from_polars(
                    read_cached_frame(record, self.dataset_id, time),
                    schema=self._schema,
                    time_range=time,
                    files=dataset_source_paths(
                        store, record, provider_paths=lmag.provider_paths(time)
                    ),
                )
        if product is None:
            data: KaguyaLmagData = lmag.read(retrieval)
            product = self._compute(
                data,
                radius_km=radius_km,
                sun_vector=sun_vector,
                sun_frame=sun_frame,
                spice_kernels=spice_kernels,
                context=context,
                backend=backend,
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
                            sun_vector=sun_vector,
                            sun_frame=sun_frame if self.name == "sza" else None,
                            spice_kernels=spice_kernels if self.name == "sza" else (),
                            context=context,
                            backend=backend,
                            lmag_version=lmag.version,
                        ),
                        "lmag_files": input_identities(retrieval.files),
                    },
                    layer="features",
                    mission="kaguya",
                    instrument="orbit",
                    product=self.name,
                    schema=KAGUYA_ORBIT_SCHEMA,
                    time_coverage=time,
                    frame=product.to_polars(),
                    source_files=tuple(
                        str(path)
                        for path in (
                            *data.files,
                            *(Path(kernel) for kernel in (spice_kernels if uses_kernels else ())),
                        )
                    ),
                    source_datasets=("kaguya.lmag",),
                    overwrite=True,
                    producer=f"sopran.kaguya.orbit.{self.name}",
                    managed=True,
                )
        product = replace(
            product, availability=retrieval.availability(product.to_xarray()["time"].values)
        )
        report_array(product, missing, label=self.dataset_id)
        return _maybe_transform(product, frame=frame, context=context, backend=backend)

    def _default_spice_kernels(
        self,
        *,
        sun_vector: Any | None,
        spice_kernels: tuple[str | Path, ...],
        context: Any | None,
        download: DownloadMode,
    ) -> tuple[str | Path, ...]:
        if self.name != "sza" or sun_vector is not None or spice_kernels:
            return spice_kernels
        if getattr(context, "_spice_kernels", ()):
            return spice_kernels
        try:
            return moon_spice_kernels(self.instrument.mission.store, download=download)
        except DatasetNotFoundError:
            if download != "never":
                raise
            # Offline without local kernels: SPICE reports the missing kernels.
            return spice_kernels

    def plot(
        self,
        time: TimeRange | None = None,
        *,
        radius_km: float = MOON_MEAN_RADIUS_KM,
        cache: CacheMode = "use",
        download: DownloadMode | None = None,
        frame: str | None = None,
        sun_vector: Any | None = None,
        sun_frame: str = "MOON_ME",
        spice_kernels: tuple[str | Path, ...] = (),
        context: Any | None = None,
        backend: str | None = None,
        missing: MissingMode = "empty",
        **kwargs: Any,
    ) -> PlotResult | object | None:
        product = self.load(
            time,
            radius_km=radius_km,
            cache=cache,
            download=download,
            frame=frame,
            sun_vector=sun_vector,
            sun_frame=sun_frame,
            spice_kernels=spice_kernels,
            context=context,
            backend=backend,
            missing=missing,
        )
        kwargs.setdefault("dataset_id", self.dataset_id)
        kwargs.setdefault("time_range", product.time)
        kwargs.setdefault("frame", self._schema.frame)
        return product.plot(**kwargs)

    def line(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        name: str | None = None,
        **load_kwargs: Any,
    ) -> PlotItem:
        """Plot item for a scalar orbit product; ``load_kwargs`` go to ``load``."""

        from sopran.core.plotting import line

        time = bound_time(self.instrument.mission, time, self.label)
        return line(lambda: self.load(time, **load_kwargs).to_xarray(), x=x, name=name or self.name)

    def lines(
        self,
        time: TimeRange | None = None,
        *,
        x: str = "time",
        components: str | tuple[str, ...] | list[str] | None = None,
        component_dim: str = "component",
        name: str | None = None,
        **load_kwargs: Any,
    ) -> PlotItem:
        """Plot item for a vector orbit product; ``load_kwargs`` go to ``load``."""

        from sopran.core.plotting import lines

        time = bound_time(self.instrument.mission, time, self.label)
        return lines(
            lambda: self.load(time, **load_kwargs).to_xarray(),
            x=x,
            components=components,
            component_dim=component_dim,
            name=name or self.name,
        )


def _maybe_transform(
    product: SopranArray, *, frame: str | None, context: Any | None, backend: str | None
) -> SopranArray:
    if frame is None or frame == product.schema.frame:
        return product
    if product.name not in {"position", "position_gse"}:
        raise ValueError("frame transform is only supported for KAGUYA orbit position vectors")
    transformed: SopranArray = product.transform(frame, context=context, backend=backend)
    return transformed


__all__ = ["GeometryArrayEndpoint", "OrbitInstrument"]
