from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from math import ceil, floor
from pathlib import Path
from typing import Any

import numpy as np

from sopran.core.errors import BackendError


@dataclass(frozen=True)
class RasterSpec:
    body: str
    product: str
    variable: str
    source: str
    units: str | None = None
    frame: str = "Moon body-fixed"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_metadata(self) -> dict[str, Any]:
        return {
            "body": self.body,
            "product": self.product,
            "variable": self.variable,
            "source": self.source,
            "units": self.units,
            "frame": self.frame,
            "metadata": self.metadata,
        }


class RasterLayer:
    """Small 2D lon/lat raster with cyclic sampling for an explicit longitude domain."""

    def __init__(
        self,
        values: Any,
        *,
        lon: Any,
        lat: Any,
        product: str,
        variable: str,
        source: str,
        units: str | None = None,
        body: str = "moon",
        frame: str = "Moon body-fixed",
        path: Path | str | None = None,
        metadata: dict[str, Any] | None = None,
        lon_domain: str | None = None,
    ) -> None:
        array = np.asarray(values, dtype=np.float64)
        lon_array = np.asarray(lon, dtype=np.float64)
        lat_array = np.asarray(lat, dtype=np.float64)
        if array.ndim != 2:
            raise ValueError("RasterLayer values must be a 2D array")
        if array.shape != (lat_array.size, lon_array.size):
            raise ValueError(
                "RasterLayer shape must match latitude and longitude axes: "
                f"{array.shape} != ({lat_array.size}, {lon_array.size})"
            )
        self.values = array
        self.lon = lon_array
        self.lat = lat_array
        self.product = product
        self.variable = variable
        self.source = source
        self.units = units
        self.body = body
        self.frame = frame
        self.path = Path(path) if path is not None else None
        self.metadata = metadata or {}
        self._sample_lon_domain = (
            _canonical_lon_domain(lon_domain) if lon_domain is not None else None
        )
        self.spec = RasterSpec(
            body=body,
            product=product,
            variable=variable,
            source=source,
            units=units,
            frame=frame,
            metadata=self.metadata,
        )

    @property
    def shape(self) -> tuple[int, int]:
        return self.values.shape

    def sample(self, *, lat: Any, lon: Any, method: str = "nearest") -> Any:
        if method != "nearest":
            raise ValueError("RasterLayer.sample currently supports method='nearest'")
        lat_values, lon_values = np.broadcast_arrays(
            np.asarray(lat, dtype=np.float64),
            np.asarray(lon, dtype=np.float64),
        )
        flat = [
            self.values[
                _nearest_index(self.lat, y),
                _nearest_lon_index(self.lon, x, self._sample_lon_domain),
            ]
            for y, x in zip(lat_values.ravel(), lon_values.ravel(), strict=True)
        ]
        sampled = np.asarray(flat, dtype=np.float64).reshape(lat_values.shape)
        if sampled.shape == ():
            return float(sampled)
        return sampled

    def interp(self, *, lat: Any, lon: Any, method: str = "nearest") -> Any:
        return self.sample(lat=lat, lon=lon, method=method)

    def to_xarray(self, *, name: str | None = None) -> Any:
        try:
            import xarray as xr
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise BackendError(
                "xarray is required for RasterLayer.to_xarray(). "
                'Install it with: pip install -e ".[moon]"'
            ) from exc
        return xr.DataArray(
            self.values,
            dims=("lat", "lon"),
            coords={"lat": self.lat, "lon": self.lon},
            name=name or self.variable,
            attrs={
                "units": self.units,
                "source": self.source,
                "product": self.product,
                "frame": self.frame,
                **self.metadata,
            },
        )


def read_geotiff(
    path: Path | str,
    *,
    product: str,
    variable: str,
    source: str,
    units: str | None,
    body: str = "moon",
    source_scale: float | None = None,
    source_offset: float | None = None,
    region: Any | None = None,
    metadata: dict[str, Any] | None = None,
) -> RasterLayer:
    rasterio = _import_rasterio()
    source_path = Path(path)
    with rasterio.open(source_path) as dataset:
        window = _region_window(rasterio, dataset, region)
        band = dataset.read(1, masked=True, window=window)
        values = np.asarray(band.filled(np.nan), dtype=np.float64)
        scale = _first_numeric(getattr(dataset, "scales", None), default=1.0)
        offset = _first_numeric(getattr(dataset, "offsets", None), default=0.0)
        if scale == 1.0 and offset == 0.0 and source_scale is not None:
            scale = float(source_scale)
            offset = float(source_offset or 0.0)
        if scale != 1.0 or offset != 0.0:
            values = values * scale + offset
        row_offset = 0 if window is None else int(window.row_off)
        col_offset = 0 if window is None else int(window.col_off)
        lon = np.asarray(
            [
                dataset.xy(row_offset, col)[0]
                for col in range(col_offset, col_offset + values.shape[1])
            ]
        )
        lat = np.asarray(
            [
                dataset.xy(row, col_offset)[1]
                for row in range(row_offset, row_offset + values.shape[0])
            ]
        )
        raster_metadata = {
            "driver": dataset.driver,
            "source_width": dataset.width,
            "source_height": dataset.height,
            "width": values.shape[1],
            "height": values.shape[0],
            "crs": str(dataset.crs) if dataset.crs is not None else None,
            "transform": tuple(dataset.transform),
            "scale": scale,
            "offset": offset,
        }
        if region is not None:
            raster_metadata["region"] = _region_metadata(region)
            raster_metadata["windowed"] = window is not None
        if window is not None:
            raster_metadata["window"] = {
                "col_off": int(window.col_off),
                "row_off": int(window.row_off),
                "width": int(window.width),
                "height": int(window.height),
            }
    return RasterLayer(
        values,
        lon=lon,
        lat=lat,
        product=product,
        variable=variable,
        source=source,
        units=units,
        body=body,
        path=source_path,
        metadata={**raster_metadata, **(metadata or {})},
    )


def _import_rasterio() -> Any:
    try:
        return importlib.import_module("rasterio")
    except ModuleNotFoundError as exc:
        raise BackendError(
            "rasterio is required to load Moon GeoTIFF rasters. "
            'Install the Moon optional dependencies with: pip install -e ".[moon]"'
        ) from exc


def _nearest_index(axis: np.ndarray, value: float) -> int:
    return int(np.abs(axis - value).argmin())


def _nearest_lon_index(axis: np.ndarray, value: float, lon_domain: str | None) -> int:
    if lon_domain is not None:
        distance = np.abs((axis - value + 180) % 360 - 180)
        return int(distance.argmin())
    return _nearest_index(axis, _normalize_sample_lon(axis, value))


def _normalize_sample_lon(axis: np.ndarray, value: float) -> float:
    if axis.size == 0:
        return float(value)
    if np.nanmin(axis) < 0.0:
        return _convert_lon(float(value), "-180_180")
    return _convert_lon(float(value), "0_360")


def _first_numeric(values: Any, *, default: float) -> float:
    if values is None:
        return default
    try:
        value = values[0]
    except (IndexError, TypeError):
        return default
    if value is None:
        return default
    return float(value)


def _region_window(rasterio: Any, dataset: Any, region: Any | None) -> Any | None:
    if region is None:
        return None
    lon, lat = _region_lon_lat_for_raster(dataset, region)
    if lon[0] > lon[1]:
        return None
    left, right = min(lon), max(lon)
    bottom, top = min(lat), max(lat)
    raw = rasterio.windows.from_bounds(
        left,
        bottom,
        right,
        top,
        transform=dataset.transform,
    )
    col_start = max(floor(raw.col_off), 0)
    row_start = max(floor(raw.row_off), 0)
    col_stop = min(ceil(raw.col_off + raw.width), int(dataset.width))
    row_stop = min(ceil(raw.row_off + raw.height), int(dataset.height))
    if col_stop <= col_start or row_stop <= row_start:
        raise ValueError("region does not overlap raster")
    return rasterio.windows.Window(
        col_start,
        row_start,
        col_stop - col_start,
        row_stop - row_start,
    )


def _region_lon_lat_for_raster(
    dataset: Any,
    region: Any,
) -> tuple[tuple[float, float], tuple[float, float]]:
    lon, lat = _region_lon_lat(region)
    target_domain = _raster_lon_domain(dataset)
    source_domain = _region_lon_domain(region)
    if target_domain != source_domain:
        lon = tuple(_convert_lon(value, target_domain) for value in lon)  # type: ignore[assignment]
    return lon, lat


def _region_lon_lat(region: Any) -> tuple[tuple[float, float], tuple[float, float]]:
    if isinstance(region, dict):
        lon = region["lon"]
        lat = region["lat"]
    else:
        lon = region.lon
        lat = region.lat
    return (
        (float(lon[0]), float(lon[1])),
        (float(lat[0]), float(lat[1])),
    )


def _region_lon_domain(region: Any) -> str:
    if isinstance(region, dict):
        return _canonical_lon_domain(str(region.get("lon_domain", "0_360")))
    return _canonical_lon_domain(str(getattr(region, "lon_domain", "0_360")))


def _raster_lon_domain(dataset: Any) -> str:
    bounds = getattr(dataset, "bounds", None)
    if bounds is not None and float(bounds.left) < 0.0:
        return "-180_180"
    return "0_360"


def _convert_lon(value: float, lon_domain: str) -> float:
    lon_domain = _canonical_lon_domain(lon_domain)
    if lon_domain == "0_360":
        return float(value % 360.0)
    converted = (float(value) + 180.0) % 360.0 - 180.0
    return float(180.0 if converted == -180.0 and value > 0 else converted)


def _canonical_lon_domain(lon_domain: str) -> str:
    if lon_domain == "minus180_180":
        return "-180_180"
    if lon_domain in {"0_360", "-180_180"}:
        return lon_domain
    raise ValueError("lon_domain must be '0_360', '-180_180', or 'minus180_180'")


def _region_metadata(region: Any) -> dict[str, Any]:
    to_metadata = getattr(region, "to_metadata", None)
    if callable(to_metadata):
        return dict(to_metadata())
    if isinstance(region, dict):
        return {str(key): value for key, value in region.items()}
    lon, lat = _region_lon_lat(region)
    return {"lon": list(lon), "lat": list(lat)}
