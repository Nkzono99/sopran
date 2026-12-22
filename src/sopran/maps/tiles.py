"""Finding and joining the tiles of a map distributed as many latitude-longitude tiles.

High-resolution lunar products (KAGUYA TC DTM, SLDEM2015 tiles, ...) are split
into rectangular tiles of a fixed size in latitude and longitude on one global
pixel grid. :class:`TileGrid` describes that grid; :meth:`TileGrid.tiles` lists the
tiles a :class:`~sopran.maps.Region` overlaps and :meth:`TileGrid.window` gives the
pixel centres of the region on the global grid, so that tiles can be read
independently and placed into one array with :func:`place_tile`.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor, isclose
from typing import Literal

import numpy as np

from sopran.maps import Region

_EPSILON = 1e-9


@dataclass(frozen=True, order=True)
class TileBounds:
    """Latitude and east-longitude edges of one tile, in degrees (lon in [0, 360])."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float

    def to_metadata(self) -> dict[str, float]:
        return {
            "lat_min": self.lat_min,
            "lat_max": self.lat_max,
            "lon_min": self.lon_min,
            "lon_max": self.lon_max,
        }


@dataclass(frozen=True)
class GridWindow:
    """Pixel centres of a region on a tiled global grid.

    ``rows`` and ``columns`` are global pixel indices (row 0 is the northernmost row,
    column 0 starts at longitude 0); ``lat`` and ``lon`` are their centres, with
    ``lon`` in ``lon_domain`` and increasing.
    """

    rows: np.ndarray
    columns: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    lon_domain: str
    stride: int

    @property
    def shape(self) -> tuple[int, int]:
        return int(self.rows.size), int(self.columns.size)


@dataclass(frozen=True)
class TileGrid:
    """A global simple-cylindrical pixel grid split into equal latitude-longitude tiles.

    ``pixels_per_degree`` is the grid resolution, ``tile_lat_deg`` and
    ``tile_lon_deg`` the tile size, and ``lat_coverage`` the latitudes the product
    covers. Tile edges lie on multiples of the tile size from latitude -90 and
    longitude 0. ``registration`` says where the pixels lie: with ``"area"`` pixel
    edges lie on the tile edges, so the first centre is half a pixel inside; with
    ``"gridline"`` the first row and column are centred on the tile's north and west
    edges, and the south and east edges belong to the neighbouring tiles.
    """

    pixels_per_degree: int
    tile_lat_deg: float
    tile_lon_deg: float
    lat_coverage: tuple[float, float] = (-90.0, 90.0)
    registration: Literal["area", "gridline"] = "area"

    def __post_init__(self) -> None:
        if self.pixels_per_degree <= 0:
            raise ValueError("pixels_per_degree must be positive")
        for size, span in ((self.tile_lat_deg, 180.0), (self.tile_lon_deg, 360.0)):
            if size <= 0 or not isclose(span / size, round(span / size)):
                raise ValueError("tile sizes must divide 180 (latitude) and 360 (longitude)")

    @property
    def first_centre(self) -> float:
        """Centre of a tile's first row and column, in pixels from its north and west edges."""

        return 0.5 if self.registration == "area" else 0.0

    @property
    def global_shape(self) -> tuple[int, int]:
        return 180 * self.pixels_per_degree, 360 * self.pixels_per_degree

    def tiles(self, region: Region) -> tuple[TileBounds, ...]:
        """Tiles whose area overlaps ``region`` (a point region gets the tile holding it)."""

        _check_region(region)
        south = max(region.lat[0], self.lat_coverage[0])
        north = min(region.lat[1], self.lat_coverage[1])
        if south > north:
            return ()
        lat_edges = _edges_overlapping(south, north, self.tile_lat_deg, origin=-90.0)
        lat_edges = [
            edge for edge in lat_edges
            if edge >= self.lat_coverage[0] - _EPSILON
            and edge + self.tile_lat_deg <= self.lat_coverage[1] + _EPSILON
        ]
        lon_edges: list[float] = []
        for start, stop in _lon_intervals(region):
            for edge in _edges_overlapping(start, stop, self.tile_lon_deg, origin=0.0):
                edge = edge % 360.0
                if not any(isclose(edge, seen) for seen in lon_edges):
                    lon_edges.append(edge)
        return tuple(
            TileBounds(lat, lat + self.tile_lat_deg, lon, lon + self.tile_lon_deg)
            for lat in sorted(lat_edges, reverse=True)
            for lon in sorted(lon_edges)
        )

    def window(self, region: Region, *, stride: int = 1) -> GridWindow:
        """Global pixel centres inside ``region``, every ``stride``-th pixel of the grid.

        On a ``"gridline"`` grid the region's south and east edges are exclusive, so that
        a region with the bounds of one tile takes the pixels of that tile only.
        """

        _check_region(region)
        if stride < 1:
            raise ValueError("stride must be a positive integer")
        ppd = self.pixels_per_degree
        centre = self.first_centre
        north = min(region.lat[1], self.lat_coverage[1])
        south = max(region.lat[0], self.lat_coverage[0])
        first_row = ceil((90.0 - north) * ppd - centre - _EPSILON)
        last_row = self._last_index((90.0 - south) * ppd)
        rows = _aligned(first_row, last_row, stride)
        lat = 90.0 - (rows + centre) / ppd
        output_domain = (
            ("-180_180" if region.lon_domain == "0_360" else "0_360")
            if region.crosses_lon_boundary
            else region.lon_domain
        )
        start, stop = region.to_lon_domain("0_360").lon
        if stop < start or (stop == start and region.lon_span >= 360.0):
            stop += 360.0
        first_column = ceil(start * ppd - centre - _EPSILON)
        last_column = self._last_index(stop * ppd)
        unwrapped = _aligned(first_column, last_column, stride)
        columns = unwrapped % (360 * ppd)
        lon = (unwrapped + centre) / ppd
        lon = (lon + 180.0) % 360.0 - 180.0 if output_domain == "-180_180" else lon % 360.0
        if lon.size > 1 and np.any(np.diff(lon) <= 0):
            raise ValueError(
                f"Region longitude {region.lon} does not give increasing longitudes in "
                f"{output_domain}; split the region"
            )
        return GridWindow(rows, columns, lat, lon, output_domain, stride)

    def _last_index(self, edge: float) -> int:
        """Last pixel whose centre lies before ``edge`` (pixels from the grid's origin)."""

        if self.registration == "area":
            return floor(edge - self.first_centre + _EPSILON)
        return ceil(edge - _EPSILON) - 1

    def tile_slices(
        self, tile: TileBounds, window: GridWindow
    ) -> tuple[slice, slice, slice, slice] | None:
        """Where ``tile`` meets ``window``: (tile rows, tile columns, output rows, output columns).

        Each slice is a step slice into the tile's own pixels or the output array;
        ``None`` when the tile holds no pixel of the window.
        """

        ppd = self.pixels_per_degree
        tile_row0 = int(round((90.0 - tile.lat_max) * ppd))
        tile_rows = int(round((tile.lat_max - tile.lat_min) * ppd))
        tile_col0 = int(round(tile.lon_min * ppd))
        tile_cols = int(round((tile.lon_max - tile.lon_min) * ppd))
        row_hits = np.flatnonzero(
            (window.rows >= tile_row0) & (window.rows < tile_row0 + tile_rows)
        )
        column_hits = np.flatnonzero(
            (window.columns >= tile_col0) & (window.columns < tile_col0 + tile_cols)
        )
        if not row_hits.size or not column_hits.size:
            return None
        stride = window.stride
        return (
            _step_slice(window.rows[row_hits] - tile_row0, stride),
            _step_slice(window.columns[column_hits] - tile_col0, stride),
            _step_slice(row_hits, 1),
            _step_slice(column_hits, 1),
        )


def _check_region(region: Region) -> None:
    if region.lon_direction != "east_positive" or region.lat_type != "planetocentric":
        raise ValueError("tiled maps use east-positive longitude and planetocentric latitude")
    if not -90.0 <= region.lat[0] <= region.lat[1] <= 90.0:
        raise ValueError("tiled maps need ordered latitude bounds in [-90, 90]")


def _edges_overlapping(start: float, stop: float, size: float, *, origin: float) -> list[float]:
    """Lower edges of tiles of ``size`` from ``origin`` that overlap [start, stop]."""

    first = floor((start - origin) / size + _EPSILON)
    last = ceil((stop - origin) / size - _EPSILON) - 1 if stop > start else first
    return [origin + index * size for index in range(first, max(first, last) + 1)]


def _lon_intervals(region: Region) -> list[tuple[float, float]]:
    start, stop = region.to_lon_domain("0_360").lon
    if stop > start or (stop == start and region.lon_span < 360.0):
        return [(start, stop)]
    if stop == start:
        return [(0.0, 360.0)]
    if stop == 0.0:  # the region ends at longitude 360
        return [(start, 360.0)]
    return [(start, 360.0), (0.0, stop)]


def _aligned(first: int, last: int, stride: int) -> np.ndarray:
    """Indices in [first, last] that are multiples of ``stride`` (on the global grid)."""

    start = -(-first // stride) * stride
    return np.arange(start, last + 1, stride, dtype=np.int64)


def _step_slice(indices: np.ndarray, step: int) -> slice:
    start = int(indices[0])
    stop = int(indices[-1]) + 1
    expected = np.arange(start, stop, step)
    if expected.size != indices.size or np.any(expected != indices):
        raise ValueError("tile pixels are not evenly spaced")  # pragma: no cover - invariant
    return slice(start, stop, step)


__all__ = ["GridWindow", "TileBounds", "TileGrid"]
