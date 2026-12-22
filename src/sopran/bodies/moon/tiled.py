"""Moon surface products distributed as many latitude-longitude tiles.

A :class:`TiledSurfaceSource` names the provider, the tile grid and how a tile's
label and image are named in the provider's archive. ``moon.dem.plan(source=...,
region=...)`` lists the tiles a region needs, ``load()`` retrieves the missing ones
per the download policy, reads only the region's window of each tile and joins
them into one :class:`~sopran.maps.RasterLayer`. Tiles stay in the Store at
``raw/moon/<provider>/<provider_path>`` exactly as distributed.

To add a tiled product, describe it with a :class:`TiledSurfaceSource` and add it
to :data:`TILED_SURFACE_SOURCES` (and its id to ``SURFACE_SOURCES``).
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from sopran.core.archive import ArchiveFiles, FileResult
from sopran.core.availability import Availability, MissingMode, MissingUnit
from sopran.core.config import DownloadMode
from sopran.core.errors import DatasetNotFoundError, DecodeError, DownloadError
from sopran.core.plan import PlannedFile
from sopran.core.store import Store
from sopran.maps import RasterLayer, Region
from sopran.maps.pds3_image import Pds3MapImage, metres_per_unit, read_pds3_map_label
from sopran.maps.tiles import TileBounds, TileGrid

from .sources import canonical_source_id

#: Reference radius of lunar heights when a label gives radii and no A_AXIS_RADIUS.
MOON_REFERENCE_RADIUS_KM = 1737.4
#: Default limit on the number of pixels one load assembles (8 bytes each).
DEFAULT_MAX_PIXELS = 100_000_000
DARTS_PDS3_BASE_URL = "https://data.darts.isas.jaxa.jp/pub/pds3/"
IMBRIUM_BASE_URL = "https://imbrium.mit.edu/"


@dataclass(frozen=True)
class TileFiles:
    """Archive-relative paths of one tile's image and detached label."""

    data: str
    label: str

    @property
    def name(self) -> str:
        return self.data.rsplit("/", 1)[-1].rsplit(".", 1)[0]


@dataclass(frozen=True)
class TiledSurfaceSource:
    """A Moon surface product distributed as PDS3 tiles on one global grid."""

    source_id: str
    product: str
    provider: str
    base_url: str
    grid: TileGrid
    tile_files: Callable[[TileBounds], TileFiles]
    description: str
    landing_page: str | None = None
    version: str | None = None
    tile_size: str | None = None
    frame: str = "MOON_ME"
    frame_basis: str | None = None
    license_note: str | None = None
    acknowledgement: str | None = None

    def tiles(self, region: Region) -> tuple[TileBounds, ...]:
        return self.grid.tiles(region)

    def archive(self, store: Store) -> ArchiveFiles:
        return ArchiveFiles(store, "moon", self.provider, self.base_url)

    def planned(self, store: Store, region: Region) -> tuple[PlannedFile, ...]:
        archive = self.archive(store)
        planned: list[PlannedFile] = []
        for tile in self.tiles(region):
            files = self.tile_files(tile)
            planned.append(archive.planned(files.label, role="label"))
            planned.append(archive.planned(files.data, note=self.tile_size))
        return tuple(planned)

    def to_metadata(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "product": self.product,
            "provider": self.provider,
            "base_url": self.base_url,
            "pixels_per_degree": self.grid.pixels_per_degree,
            "tile_deg": [self.grid.tile_lat_deg, self.grid.tile_lon_deg],
            "pixel_registration": self.grid.registration,
            "lat_coverage": list(self.grid.lat_coverage),
            "description": self.description,
            "landing_page": self.landing_page,
            "version": self.version,
            "tile_size": self.tile_size,
            "frame": self.frame,
            "frame_basis": self.frame_basis,
            "license_note": self.license_note,
            "acknowledgement": self.acknowledgement,
        }


def _tc_latitude(value: float) -> str:
    degrees = int(round(value))
    return f"{'S' if degrees < 0 else 'N'}{abs(degrees):02d}"


def kaguya_tc_dtm_map_files(tile: TileBounds) -> TileFiles:
    """``sln-l-tc-5-dtm-map-v2.0/lon000/data/DTM_MAP_02_N03E000N00E003SC.img`` and ``.lbl``.

    The name gives the upper-left (north, west) corner then the lower-right
    (south, east) corner; one archive volume ``lonNNN`` holds each 3-degree
    longitude column.
    """

    west = int(round(tile.lon_min))
    east = int(round(tile.lon_max))
    name = (
        f"DTM_MAP_02_{_tc_latitude(tile.lat_max)}E{west:03d}"
        f"{_tc_latitude(tile.lat_min)}E{east:03d}SC"
    )
    directory = f"sln-l-tc-5-dtm-map-v2.0/lon{west:03d}/data"
    return TileFiles(data=f"{directory}/{name}.img", label=f"{directory}/{name}.lbl")


def sldem2015_512_files(tile: TileBounds) -> TileFiles:
    """``DATA/SLDEM2015/TILES/FLOAT_IMG/SLDEM2015_512_00N_30N_000_045_FLOAT.IMG`` and ``.LBL``.

    Latitudes are written south bound first, both in the tile's hemisphere
    (``30S_00S`` south of the equator, ``00N_30N`` north of it).
    """

    hemisphere = "S" if tile.lat_max <= 0 else "N"
    south = abs(int(round(tile.lat_min)))
    north = abs(int(round(tile.lat_max)))
    name = (
        f"SLDEM2015_512_{south:02d}{hemisphere}_{north:02d}{hemisphere}_"
        f"{int(round(tile.lon_min)):03d}_{int(round(tile.lon_max)):03d}_FLOAT"
    )
    directory = "DATA/SLDEM2015/TILES/FLOAT_IMG"
    return TileFiles(data=f"{directory}/{name}.IMG", label=f"{directory}/{name}.LBL")


_LOLA_ME = (
    'PDS LOLA and SLDEM2015 labels: COORDINATE_SYSTEM_NAME = "MEAN EARTH/POLAR AXIS OF DE421"'
)

TILED_SURFACE_SOURCES: dict[str, TiledSurfaceSource] = {
    "kaguya.tc.dtm_map_v2": TiledSurfaceSource(
        source_id="kaguya.tc.dtm_map_v2",
        product="dem",
        provider="darts-pds3",
        base_url=DARTS_PDS3_BASE_URL,
        # The labels give the corner pixels' centres on the tile's north and west edges.
        grid=TileGrid(
            pixels_per_degree=4096, tile_lat_deg=3.0, tile_lon_deg=3.0, registration="gridline"
        ),
        tile_files=kaguya_tc_dtm_map_files,
        description=(
            "SELENE/KAGUYA Terrain Camera DTM MAP v2.0 (SLN-L-TC-5-DTM-MAP-V2.0): DTMs from "
            "TC stereo pairs mosaicked into 3 x 3 degree tiles, 4096 pixels per degree "
            "(about 7.4 m at the equator), 60 tiles per 3-degree longitude volume."
        ),
        landing_page="https://darts.isas.jaxa.jp/en/datasets/sln-l-tc-5-dtm-map-v2.0",
        version="v2.0",
        tile_size="about 288 MB per tile",
        frame="MOON_ME",
        frame_basis=(
            "Assumed MOON_ME as for SELENE TC map products; the label's "
            "COORDINATE_SYSTEM_NAME is recorded in the result's metadata."
        ),
        license_note="ISAS/JAXA data policy: https://www.isas.jaxa.jp/en/researchers/data-policy/",
        acknowledgement=(
            "We thank the SELENE(KAGUYA) TC team and the SELENE Data Archive for providing "
            "the SELENE(KAGUYA) data."
        ),
    ),
    "lro.lola.sldem2015_512ppd_tiles": TiledSurfaceSource(
        source_id="lro.lola.sldem2015_512ppd_tiles",
        product="dem",
        provider="mit-imbrium",
        base_url=IMBRIUM_BASE_URL,
        grid=TileGrid(
            pixels_per_degree=512, tile_lat_deg=30.0, tile_lon_deg=45.0,
            lat_coverage=(-60.0, 60.0),
        ),
        tile_files=sldem2015_512_files,
        description=(
            "SLDEM2015 (LOLA + SELENE/KAGUYA TC merged DEM, Barker et al. 2016) as 30 x 45 "
            "degree float tiles at 512 pixels per degree, 60S-60N."
        ),
        landing_page="https://pgda.gsfc.nasa.gov/products/54",
        version="2015",
        tile_size="about 1.4 GB per tile",
        frame="MOON_ME",
        frame_basis=_LOLA_ME,
    ),
}

def tiled_source(source: str | None) -> TiledSurfaceSource | None:
    """The tiled source of ``source`` (an id or alias), or ``None`` for other sources."""

    if source is None:
        return None
    return TILED_SURFACE_SOURCES.get(canonical_source_id(source))


def require_region(source: TiledSurfaceSource, region: Any) -> Region:
    if not isinstance(region, Region):
        raise ValueError(
            f"{source.source_id} is split into tiles: pass region=spn.Region(lon=..., lat=...) "
            "(or use a View with a region) so that only the tiles it needs are read"
        )
    if region.body != "moon":
        raise ValueError(f"{source.source_id} needs a Moon Region, got body={region.body!r}")
    return region


@dataclass(frozen=True)
class _TileRead:
    tile: TileBounds
    files: TileFiles
    data: Path | None
    label: Path | None
    reason: str | None


def _resolve_tile(
    archive: ArchiveFiles, files: TileFiles, *, download: DownloadMode, version: str | None
) -> tuple[FileResult, FileResult | None]:
    label = archive.resolve(files.label, download=download, data_version=version)
    if label.path is None:
        return label, None
    return label, archive.resolve(files.data, download=download, data_version=version)


def _check_label(source: TiledSurfaceSource, tile: TileBounds, image: Pds3MapImage) -> None:
    ppd = source.grid.pixels_per_degree
    lines = int(round((tile.lat_max - tile.lat_min) * ppd))
    samples = int(round((tile.lon_max - tile.lon_min) * ppd))
    first = source.grid.first_centre / ppd
    lat_ok = np.allclose(
        [image.lat_centres[0], image.lat_centres[-1]],
        [tile.lat_max - first, tile.lat_min + 1.0 / ppd - first],
        atol=1e-3 / ppd,
    )
    lon_first = (image.lon_centres[0] - (tile.lon_min + first) + 180.0) % 360.0 - 180.0
    if (
        abs(image.map_resolution - ppd) > 1e-9 * ppd
        or (image.lines, image.samples) != (lines, samples)
        or not lat_ok
        or abs(lon_first) > 1e-3 / ppd
    ):
        raise DecodeError(
            f"{image.label_path.name} does not describe the {source.source_id} tile "
            f"{tile.to_metadata()}: label has {image.lines} x {image.samples} pixels at "
            f"{image.map_resolution} pixel/deg over lat {image.lat_bounds}, lon "
            f"{image.lon_bounds}; SOPRAN expects {lines} x {samples} at {ppd} pixel/deg"
        )


def _to_height_m(values: np.ndarray, image: Pds3MapImage) -> tuple[np.ndarray, dict[str, Any]]:
    """Heights in metres above the reference radius, and how they were derived.

    PDS labels may give heights or radii, in metres or kilometres (``OFFSET`` set to
    the reference radius gives radii). Lunar heights lie within about 11 km of the
    reference sphere, so values above 1000 km are radii.
    """

    factor = metres_per_unit(image.unit)
    if factor is None:
        raise DecodeError(
            f"{image.label_path.name}: UNIT = {image.unit!r} is not a length; cannot give "
            "heights in metres"
        )
    metres = values * factor
    radius_km = image.a_axis_radius_km or MOON_REFERENCE_RADIUS_KM
    finite = metres[np.isfinite(metres)]
    if finite.size and float(np.median(finite)) > 1.0e6:
        derived = {"label_values": "radius", "reference_radius_km": radius_km}
        return metres - radius_km * 1000.0, derived
    return metres, {"label_values": "height", "reference_radius_km": radius_km}


def load_tiled_raster(
    source: TiledSurfaceSource,
    *,
    region: Region,
    store: Store,
    download: DownloadMode,
    variable: str,
    stride: int = 1,
    max_pixels: int | None = DEFAULT_MAX_PIXELS,
    missing: MissingMode = "warn",
    metadata: dict[str, Any] | None = None,
) -> RasterLayer:
    """Retrieve the tiles ``region`` needs, read its window from each and join them."""

    window = source.grid.window(region, stride=stride)
    if not window.rows.size or not window.columns.size:
        raise ValueError(
            f"Region lat {region.lat}, lon {region.lon} holds no pixel centre of "
            f"{source.source_id} (coverage lat {source.grid.lat_coverage})"
        )
    pixels = window.rows.size * window.columns.size
    if max_pixels is not None and pixels > max_pixels:
        suggested = int(np.ceil(np.sqrt(pixels * stride * stride / max_pixels)))
        raise ValueError(
            f"{source.source_id} over this region is {window.shape[0]} x {window.shape[1]} "
            f"pixels ({pixels * 8 / 1e9:.1f} GB as float64), above max_pixels={max_pixels}. "
            f"Narrow the region, pass stride={suggested} to keep every {suggested}th pixel, "
            "or raise max_pixels="
        )
    archive = source.archive(store)
    values = np.full(window.shape, np.nan, dtype=np.float64)
    tiles = source.tiles(region)
    reads = [_read_tile(source, archive, tile, download=download) for tile in tiles]
    present = [read for read in reads if read.data is not None and read.label is not None]
    missing_units = [
        MissingUnit(None, read.reason, read.files.data, detail=read.files.name)  # type: ignore[arg-type]
        for read in reads
        if read.reason is not None
    ]
    if not present:
        reasons = sorted({str(unit.reason) for unit in missing_units})
        hint = (
            " Pass download='missing' to retrieve them"
            + (f" ({source.tile_size})" if source.tile_size else "")
            + "."
            if "not_downloaded" in reasons
            else ""
        )
        raise DatasetNotFoundError(
            f"moon.{variable} ({source.source_id}) has none of the {len(tiles)} tiles this "
            f"region needs ({', '.join(reasons)}).{hint} See moon.{variable}.plan(source="
            f"'{source.source_id}', region=...) for the files and their raw paths."
        )
    labels: list[dict[str, Any]] = []
    datum: dict[str, Any] = {}
    for read in present:
        assert read.label is not None and read.data is not None
        image = read_pds3_map_label(read.label)
        _check_label(source, read.tile, image)
        slices = source.grid.tile_slices(read.tile, window)
        if slices is None:
            continue
        tile_rows, tile_columns, out_rows, out_columns = slices
        heights, datum = _to_height_m(image.read(read.data, tile_rows, tile_columns), image)
        values[out_rows, out_columns] = heights
        labels.append({"tile": read.files.name, **image.to_metadata()})
    availability = Availability(None, tuple(missing_units))
    availability.report(missing, label=f"moon.{variable} ({source.source_id})", stacklevel=4)
    root = store.raw_path().parent
    source_files = tuple(
        _store_relative(path, root)
        for read in present
        for path in (read.label, read.data)
        if path is not None
    )
    return RasterLayer(
        values,
        lat=window.lat,
        lon=window.lon,
        product=source.product,
        variable=variable,
        source=source.source_id,
        units="m",
        frame=source.frame,
        lon_domain=window.lon_domain,
        path=present[0].data if len(present) == 1 else None,
        availability=availability,
        metadata={
            **(metadata or {}),
            "tiled_source": source.to_metadata(),
            "tiles": [read.files.name for read in reads],
            "stride": stride,
            "pixels_per_degree": source.grid.pixels_per_degree / stride,
            "pixel_registration": source.grid.registration,
            "height": datum,
            "labels": labels,
            "source_files": source_files,
            "frame_basis": source.frame_basis,
        },
    )


def download_tiles(
    source: TiledSurfaceSource, *, region: Region, store: Store, overwrite: bool = False
) -> tuple[Path, ...]:
    """Retrieve the label and image of every tile ``region`` needs; return the images.

    Tiles the provider does not have are skipped with a warning.
    """

    archive = source.archive(store)
    policy: DownloadMode = "always" if overwrite else "missing"
    paths: list[Path] = []
    absent: list[str] = []
    for tile in source.tiles(region):
        read = _read_tile(source, archive, tile, download=policy)
        if read.data is None:
            absent.append(f"{read.files.data} ({read.reason})")
        else:
            paths.append(read.data)
    if not paths and absent:
        raise DownloadError(
            f"{source.source_id}: no tile of the region could be retrieved: " + "; ".join(absent)
        )
    if absent:
        warnings.warn(
            f"{source.source_id}: {len(absent)} tiles are not at the provider: "
            + "; ".join(absent[:5]),
            UserWarning,
            stacklevel=3,
        )
    return tuple(paths)


def _read_tile(
    source: TiledSurfaceSource, archive: ArchiveFiles, tile: TileBounds, *, download: DownloadMode
) -> _TileRead:
    files = source.tile_files(tile)
    label, data = _resolve_tile(archive, files, download=download, version=source.version)
    if label.path is None:
        return _TileRead(tile, files, None, None, label.reason)
    assert data is not None
    if data.path is None:
        return _TileRead(tile, files, None, label.path, data.reason)
    return _TileRead(tile, files, data.path, label.path, None)


def _store_relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


__all__ = [
    "TILED_SURFACE_SOURCES",
    "TileFiles",
    "TiledSurfaceSource",
    "download_tiles",
    "kaguya_tc_dtm_map_files",
    "load_tiled_raster",
    "sldem2015_512_files",
    "tiled_source",
]

