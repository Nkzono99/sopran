from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast, overload

from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.store import Store
from sopran.maps import Region
from sopran.maps.raster import RasterLayer

from . import guides, loaders, tiled
from .diviner import DivinerTemperature
from .diviner_rdr import DivinerRdr
from .grail import GrailGravity
from .lp_spectrometers import LpAbundanceMap, LpNeutronMap
from .models import format_list
from .parameters import surface_parameters
from .schema import MOON_SURFACE_SCHEMA
from .sources import SURFACE_SOURCE_INFO, SURFACE_SOURCES, canonical_source_id

if TYPE_CHECKING:
    import pandas as pd

    from sopran.core.view import View

    from .magnetic_anomalies import AnomalyCatalog

# Products whose geometry depends on an epoch and, without an explicit Sun vector, SPICE.
_TIME_DEPENDENT_PRODUCTS = frozenset({"shadow", "illumination", "sza"})
_SurfaceProduct = Literal[
    "dem",
    "elevation",
    "height",
    "svm",
    "surface_vector_map",
    "svm_tsunakawa2015",
    "tsunakawa_svm2015",
    "svm_ravat2020",
    "lunar_magnetic_anomaly",
    "shadow",
    "shadow_map",
    "shadow_fraction",
    "illumination",
    "illumination_map",
    "visibility",
    "sza",
    "solar_zenith_angle",
]


class Moon:
    """Body-first entry point for Moon map products."""

    name = "moon"

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        view: View | None = None,
    ) -> None:
        self.view = view
        self.store = store or (view.project.store if view is not None else Store())
        self.download = resolve_download_mode(
            download if download is not None else (view.context.download if view else None)
        )
        self.dem = SurfaceEndpoint(
            self,
            "dem",
            "DEM",
            default_source="lro.lola.dem_118m",
            variable="dem",
            units="m",
        )
        self.svm_tsunakawa2015 = SurfaceEndpoint(
            self,
            "svm",
            "Tsunakawa 2015 SVM",
            default_source="kaguya.lmag.svm_tsunakawa2015",
            default_model="tsunakawa2015",
            variable="svm_tsunakawa2015",
            units="nT",
        )
        self.svm_ravat2020 = SurfaceEndpoint(
            self,
            "svm",
            "Ravat 2020 surface field",
            default_source="ravat2020.l1",
            default_model="ravat2020",
            variable="svm_ravat2020",
            units="nT",
        )
        self.svm = self.svm_tsunakawa2015
        self.surface_temperature = DivinerTemperature(self)
        self.diviner_rdr = DivinerRdr(self)
        self.gravity = GrailGravity(self)
        self.lp_abundance = LpAbundanceMap(self)
        self.lp_neutrons = LpNeutronMap(self)
        self.shadow = SurfaceEndpoint(self, "shadow", "Shadow map")
        self.illumination = SurfaceEndpoint(self, "illumination", "Illumination map")
        self.sza = SurfaceEndpoint(self, "sza", "Solar zenith angle")

    @classmethod
    def from_view(cls, view: View) -> Moon:
        """Build Moon endpoints that default to the view's region, time, kernels and Store."""

        return cls(view=view)

    def info(self) -> InfoPage:
        return InfoPage(
            title="Moon",
            lines=(
                "dem: digital elevation model endpoint",
                "surface_temperature: Diviner GCP temperature by local time",
                "diviner_rdr: Diviner detector observations and footprints",
                "gravity: GRAIL GL0420A radial gravity model",
                "lp_abundance, lp_neutrons: Lunar Prospector surface maps",
                "svm: default Tsunakawa lunar magnetic anomaly SVM endpoint",
                "svm_tsunakawa2015: explicit Tsunakawa SVM endpoint",
                "svm_ravat2020: Ravat et al. 2020 surface field (component=total/br/btheta/bphi)",
                "magnetic_anomalies(): cited reference locations and proximity search",
                "shadow: SZA-threshold and terrain-ray shadow map endpoint",
                "illumination: SZA-threshold illumination map endpoint",
                "sza: solar zenith angle endpoint with explicit or SPICE Sun geometry",
                "schema: " + format_list(variable.name for variable in self.schema().variables),
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return guides.moon_guide(language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def schema(self) -> InstrumentSchema:
        return MOON_SURFACE_SCHEMA

    def example(self) -> GuidePage:
        return guides.moon_example()

    def endpoints(self) -> dict[str, Any]:
        return {key: getattr(self, key) for key in (
            "dem", "svm_tsunakawa2015", "svm_ravat2020", "sza", "shadow", "illumination",
            "gravity", "lp_abundance", "lp_neutrons", "surface_temperature", "diviner_rdr",
        )}

    def magnetic_anomalies(
        self,
        catalog: AnomalyCatalog = "blewett2011",
        *,
        name: str | None = None,
        near: tuple[float, float] | None = None,
        radius_deg: float | None = None,
    ) -> pd.DataFrame:
        """List literature anomalies; near=(east longitude, latitude) in degrees.

        Catalogs: 'blewett2011' (corrected), 'oliveira2017', or 'all'.
        Fields are regional peak nT at 30 km; radii are inversion domains.
        See magnetic_anomalies.magnetic_anomalies for columns and limitations.
        """
        from .magnetic_anomalies import magnetic_anomalies

        return magnetic_anomalies(catalog, name=name, near=near, radius_deg=radius_deg)

    @overload
    def map(self, product: _SurfaceProduct) -> SurfaceEndpoint: ...

    @overload
    def map(self, product: Literal["surface_temperature"]) -> DivinerTemperature: ...

    @overload
    def map(self, product: str) -> SurfaceEndpoint | DivinerTemperature: ...

    def map(self, product: str) -> SurfaceEndpoint | DivinerTemperature:
        endpoints: dict[str, SurfaceEndpoint | DivinerTemperature] = {
            "dem": self.dem,
            "surface_temperature": self.surface_temperature,
            "svm": self.svm,
            "svm_tsunakawa2015": self.svm_tsunakawa2015,
            "svm_ravat2020": self.svm_ravat2020,
            "shadow": self.shadow,
            "illumination": self.illumination,
            "sza": self.sza,
        }
        if product in endpoints:
            return endpoints[product]
        try:
            canonical = MOON_SURFACE_SCHEMA.variable(product).name
            return endpoints[canonical]
        except KeyError as exc:
            raise ValueError(
                "Unknown Moon surface product. Available products: "
                + format_list(variable.name for variable in MOON_SURFACE_SCHEMA.variables)
                + ". Aliases: "
                + format_list(
                    alias
                    for variable in MOON_SURFACE_SCHEMA.variables
                    for alias in variable.aliases
                )
            ) from exc


class SurfaceEndpoint:
    def __init__(
        self,
        body: Moon,
        product: str,
        label: str,
        *,
        default_source: str | None = None,
        default_model: str | None = None,
        variable: str | None = None,
        units: str | None = None,
    ) -> None:
        self.body = body
        self.product = product
        self.label = label
        self.default_source = default_source
        self.default_model = default_model
        self.variable = variable or product
        self.units = units

    def info(self) -> InfoPage:
        schema = self.schema()
        return InfoPage(
            title=f"Moon.{self.product}",
            lines=(
                f"{self.label} surface product.",
                "load supports implemented raster backends when source data is available.",
                "sources: " + format_list(self.sources()),
                "dims: " + format_list(schema.dims),
                f"units: {schema.units or 'none'}",
                f"frame: {schema.frame or 'none'}",
                "aliases: " + format_list(schema.aliases),
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return guides.surface_guide(self.product, self.label, language=language)

    def help(self, *, language: str = "ja") -> GuidePage:
        return self.guide(language=language)

    def schema(self) -> VariableSchema:
        return MOON_SURFACE_SCHEMA.variable(self.product)

    def example(self) -> GuidePage:
        return guides.surface_example(self.product)

    def sources(self) -> tuple[str, ...]:
        return SURFACE_SOURCES.get(self.product, ())

    def plan(self, **parameters: Any) -> LoadPlan:
        normalized_parameters = self._with_view_defaults(parameters)
        if self.default_source is not None and "source" not in normalized_parameters:
            normalized_parameters["source"] = self.default_source
        if self.default_model is not None and "model" not in normalized_parameters:
            normalized_parameters["model"] = self.default_model
        store = loaders.coerce_store(normalized_parameters.pop("store", self.body.store))
        policy = resolve_download_mode(normalized_parameters.pop("download", self.body.download))
        files: tuple[PlannedFile, ...] = ()
        path = normalized_parameters.get("path", normalized_parameters.get("filepath"))
        if path is not None:
            local = Path(path)
            files = (PlannedFile(str(local), "local" if local.is_file() else "manual"),)
        elif (
            tiles := tiled.tiled_source(normalized_parameters.get("source"))
        ) is not None and tiles.product == self.product:
            region = tiled.require_region(tiles, normalized_parameters.get("region"))
            files = tiles.planned(store, region)
        elif self.default_source is not None:
            source = canonical_source_id(normalized_parameters["source"])
            info = SURFACE_SOURCE_INFO.get(source)
            files = ((loaders.planned_surface_file(store, info),) if info is not None
                     else (PlannedFile(source, "manual", note="Supply the raster with path=."),))
        else:
            dem = normalized_parameters.get("dem")
            if isinstance(dem, LoadPlan):
                files = dem.files
        return LoadPlan(
            dataset_id=f"moon.{self.variable}",
            time=self.body.view.time if self.body.view else None,
            files=files,
            download=policy,
            parameters=surface_parameters(self.product, normalized_parameters),
        )

    def source_info(self, source: str | None = None) -> Any:
        source_id = canonical_source_id(source or self.default_source)
        info = SURFACE_SOURCE_INFO.get(source_id) or tiled.tiled_source(source_id)
        if info is None or info.product != self.product:
            raise ValueError(
                f"Unknown Moon.{self.product} source: {source or self.default_source!r}. "
                "Available sources: "
                + format_list(self.sources())
            )
        return info

    def acquisition_guide(
        self,
        *,
        source: str | None = None,
        language: str = "ja",
    ) -> GuidePage:
        info = self.source_info(source)
        if isinstance(info, tiled.TiledSurfaceSource):
            return guides.tiled_acquisition_guide_page(info, label=self.label, language=language)
        return guides.acquisition_guide_page(
            info,
            label=self.label,
            language=language,
        )

    def download(
        self,
        *,
        source: str | None = None,
        store: Store | None = None,
        overwrite: bool = False,
    ) -> Path:
        info = self.source_info(source)
        if isinstance(info, tiled.TiledSurfaceSource):
            raise ValueError(
                f"{info.source_id} is split into tiles: use moon.{self.variable}.download_tiles("
                f"source={info.source_id!r}, region=...) to retrieve the tiles of a region"
            )
        return loaders.download_surface_source(
            info,
            product=self.product,
            store=store if store is not None else self.body.store,
            overwrite=overwrite,
        )

    def download_tiles(
        self,
        *,
        source: str,
        region: Region | None = None,
        store: Store | None = None,
        overwrite: bool = False,
    ) -> tuple[Path, ...]:
        """Retrieve the tiles of a tiled source that ``region`` needs; return the images.

        ``region`` defaults to the View's region. Labels are retrieved with the images.
        """

        info = self.source_info(source)
        if not isinstance(info, tiled.TiledSurfaceSource):
            raise ValueError(
                f"{info.source_id} is a single file: use moon.{self.variable}.download(source=...)"
            )
        if region is None and self.body.view is not None:
            region = self.body.view.region
        return tiled.download_tiles(
            info,
            region=tiled.require_region(info, region),
            store=store if store is not None else self.body.store,
            overwrite=overwrite,
        )

    def load(self, **parameters: Any) -> RasterLayer:
        """Load the raster from ``path=`` or the Store.

        Without ``path=``, the file is read from ``raw/moon/<provider>/`` of ``store=``
        (default: the body's Store) and retrieved first when the download policy
        (``download=``, default: the body's policy) allows it.

        Tiled sources (``kaguya.tc.dtm_map_v2``, ``lro.lola.sldem2015_512ppd_tiles``)
        need ``region=``: only the tiles it overlaps are retrieved, only its window is
        read from each, and the result is one raster. ``stride=`` keeps every n-th
        pixel, ``max_pixels=`` (default 1e8) guards memory, and ``missing=``
        (``warn``/``error``/``empty``) says what to do when some tiles are absent.
        """

        if self.product in _TIME_DEPENDENT_PRODUCTS:
            return self.compute(**parameters)
        parameters = self._with_view_defaults(parameters)
        parameters.setdefault("store", self.body.store)
        parameters.setdefault("download", self.body.download)
        return cast(RasterLayer, loaders.load_surface_raster(self, **parameters))

    def compute(self, **parameters: Any) -> RasterLayer:
        plan = self.plan(**parameters)
        if self.product == "sza":
            from .sza import compute_sza_layer

            return compute_sza_layer(self, plan)
        if self.product == "illumination":
            from .illumination import compute_illumination_layer

            return compute_illumination_layer(self, plan)
        if self.product == "shadow":
            from .shadow import compute_shadow_layer

            return compute_shadow_layer(self, plan)
        raise NotImplementedError(f"Moon.{self.product}.compute() is not implemented yet")

    def _with_view_defaults(self, parameters: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(parameters)
        view = self.body.view
        if view is None:
            return normalized
        if "region" not in normalized and view.region is not None:
            normalized["region"] = view.region
        if self.product in _TIME_DEPENDENT_PRODUCTS:
            if "time" not in normalized and view.time is not None:
                normalized["time"] = view.time.start_iso
            if "spice_kernels" not in normalized and view.context.spice_kernels:
                normalized["spice_kernels"] = tuple(
                    Path(path).as_posix() for path in view.context.spice_kernels
                )
        return normalized
