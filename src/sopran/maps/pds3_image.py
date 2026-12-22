"""Windowed reading of PDS3 simple-cylindrical map images (``.LBL`` + ``.IMG``).

The label is parsed with ``pvl``; the image is a raw row-major array, which this
module maps with :func:`numpy.memmap` so that a region of a large tile is read
without loading the whole file. Everything about the array (shape, byte order,
sample type, scaling, missing values, map extent) comes from the label, so the
same reader serves LOLA, SLDEM2015 and KAGUYA TC map tiles.

Pixel centres follow the label's bounding box (``MAXIMUM_LATITUDE`` ...
``EASTERNMOST_LONGITUDE``) when it spans exactly ``LINES`` x ``LINE_SAMPLES``
pixels at ``MAP_RESOLUTION``; otherwise they follow the projection offsets with
the 0-based pixel-centre convention that GDAL's PDS driver uses
(``lat = CENTER_LATITUDE + (LINE_PROJECTION_OFFSET - line) / MAP_RESOLUTION``).
KAGUYA TC labels take the second path: their bounding box gives the centres of the
corner pixels, and their offsets the centre of the upper-left pixel (LISM product
format description, version 1.3).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from sopran.core.errors import BackendError, DecodeError

_INTEGER_TYPES = {
    "MSB_INTEGER": ">i",
    "SUN_INTEGER": ">i",
    "MAC_INTEGER": ">i",
    "INTEGER": ">i",
    "LSB_INTEGER": "<i",
    "PC_INTEGER": "<i",
    "VAX_INTEGER": "<i",
    "MSB_UNSIGNED_INTEGER": ">u",
    "SUN_UNSIGNED_INTEGER": ">u",
    "MAC_UNSIGNED_INTEGER": ">u",
    "UNSIGNED_INTEGER": ">u",
    "LSB_UNSIGNED_INTEGER": "<u",
    "PC_UNSIGNED_INTEGER": "<u",
    "VAX_UNSIGNED_INTEGER": "<u",
}
_REAL_TYPES = {
    "IEEE_REAL": ">f",
    "SUN_REAL": ">f",
    "MAC_REAL": ">f",
    "FLOAT": ">f",
    "REAL": ">f",
    "PC_REAL": "<f",
}
#: Label keywords that give a value without data; KAGUYA LISM maps write ``DUMMY``.
_MISSING_KEYS = ("MISSING_CONSTANT", "INVALID_CONSTANT", "NULL", "CORE_NULL", "DUMMY")
#: Length units of PDS labels and their size in metres.
_METRES_PER_UNIT = {
    "M": 1.0,
    "METER": 1.0,
    "METERS": 1.0,
    "METRE": 1.0,
    "KM": 1000.0,
    "KILOMETER": 1000.0,
    "KILOMETERS": 1000.0,
    "KILOMETRE": 1000.0,
}


@dataclass(frozen=True)
class Pds3MapImage:
    """What a PDS3 label says about one simple-cylindrical map image."""

    label_path: Path
    data_file: str | None
    data_offset: int
    lines: int
    samples: int
    dtype: np.dtype[Any]
    scale: float
    offset: float
    unit: str | None
    missing_values: tuple[float, ...]
    map_resolution: float
    lat_centres: np.ndarray = field(repr=False)
    lon_centres: np.ndarray = field(repr=False)
    pixel_registration: str
    a_axis_radius_km: float | None = None
    coordinate_system: str | None = None
    projection: str | None = None

    @property
    def lat_bounds(self) -> tuple[float, float]:
        half = 0.5 / self.map_resolution
        return (
            float(self.lat_centres.min() - half),
            float(self.lat_centres.max() + half),
        )

    @property
    def lon_bounds(self) -> tuple[float, float]:
        half = 0.5 / self.map_resolution
        return (
            float(self.lon_centres.min() - half),
            float(self.lon_centres.max() + half),
        )

    def to_metadata(self) -> dict[str, Any]:
        return {
            "label": self.label_path.name,
            "lines": self.lines,
            "line_samples": self.samples,
            "sample_type": self.dtype.str,
            "scaling_factor": self.scale,
            "offset": self.offset,
            "unit": self.unit,
            "missing_values": list(self.missing_values),
            "map_resolution_ppd": self.map_resolution,
            "lat_bounds": list(self.lat_bounds),
            "lon_bounds": list(self.lon_bounds),
            "pixel_registration": self.pixel_registration,
            "a_axis_radius_km": self.a_axis_radius_km,
            "coordinate_system": self.coordinate_system,
            "projection": self.projection,
        }

    def read(
        self,
        data_path: Path | str,
        rows: slice = slice(None),
        columns: slice = slice(None),
    ) -> np.ndarray:
        """Physical values (label scaling applied, missing values as NaN) of a window."""

        path = Path(data_path)
        expected = self.data_offset + self.lines * self.samples * self.dtype.itemsize
        size = path.stat().st_size
        if size < expected:
            raise DecodeError(
                f"{path} is shorter than its label {self.label_path.name} describes: "
                f"{size} bytes < {expected} bytes (truncated download?)"
            )
        image = np.memmap(
            path, dtype=self.dtype, mode="r", offset=self.data_offset,
            shape=(self.lines, self.samples),
        )
        raw = np.asarray(image[rows, columns])
        values = raw.astype(np.float64)
        if self.missing_values:
            values[np.isin(raw, np.asarray(self.missing_values, dtype=raw.dtype))] = np.nan
        if self.scale != 1.0 or self.offset != 0.0:
            values = values * self.scale + self.offset
        del image
        return values


def read_pds3_map_label(label_path: Path | str) -> Pds3MapImage:
    """Parse the IMAGE and IMAGE_MAP_PROJECTION objects of a PDS3 label."""

    path = Path(label_path)
    pvl = _import_pvl()
    try:
        label = pvl.load(str(path))
    except Exception as exc:  # pvl raises several parser errors
        raise DecodeError(f"Could not parse the PDS3 label {path}: {exc}") from exc
    image = _object(label, "IMAGE")
    projection = _object(label, "IMAGE_MAP_PROJECTION", parent=image)
    if image is None or projection is None:
        raise DecodeError(f"{path} has no IMAGE or IMAGE_MAP_PROJECTION object")
    try:
        lines = int(_number(image["LINES"]))
        samples = int(_number(image["LINE_SAMPLES"]))
        bits = int(_number(image["SAMPLE_BITS"]))
        sample_type = str(image["SAMPLE_TYPE"]).upper().replace(" ", "_")
        resolution = _number(projection["MAP_RESOLUTION"])
    except KeyError as exc:
        raise DecodeError(f"{path} lacks the label keyword {exc.args[0]}") from exc
    bands = int(_number(image.get("BANDS", 1)))
    prefix = int(_number(image.get("LINE_PREFIX_BYTES", 0)))
    suffix = int(_number(image.get("LINE_SUFFIX_BYTES", 0)))
    if bands != 1 or prefix or suffix:
        raise DecodeError(
            f"{path}: only single-band images without line prefixes or suffixes are supported"
        )
    dtype = _dtype(sample_type, bits, path)
    direction = str(projection.get("POSITIVE_LONGITUDE_DIRECTION", "EAST")).upper()
    if direction != "EAST":
        raise DecodeError(f"{path}: POSITIVE_LONGITUDE_DIRECTION = {direction} is not supported")
    data_file, data_offset = _pointer(label, path)
    lat, lon, registration = _pixel_centres(projection, lines, samples, resolution, path)
    unit = image.get("UNIT")
    radius = projection.get("A_AXIS_RADIUS")
    return Pds3MapImage(
        label_path=path,
        data_file=data_file,
        data_offset=data_offset,
        lines=lines,
        samples=samples,
        dtype=dtype,
        scale=_number(image.get("SCALING_FACTOR", 1.0)),
        offset=_number(image.get("OFFSET", 0.0)),
        unit=None if unit is None else str(unit),
        missing_values=tuple(
            _number(image[key]) for key in _MISSING_KEYS if _is_number(image.get(key))
        ),
        map_resolution=resolution,
        lat_centres=lat,
        lon_centres=lon,
        pixel_registration=registration,
        a_axis_radius_km=None if radius is None else _number(radius),
        coordinate_system=_optional_text(projection.get("COORDINATE_SYSTEM_NAME")),
        projection=_optional_text(projection.get("MAP_PROJECTION_TYPE")),
    )


def metres_per_unit(unit: str | None) -> float | None:
    """Size of a PDS length unit in metres, or ``None`` when it is not a length."""

    if unit is None:
        return None
    return _METRES_PER_UNIT.get(unit.strip().strip("<>").upper())


def _import_pvl() -> Any:
    try:
        return importlib.import_module("pvl")
    except ModuleNotFoundError as exc:
        raise BackendError(
            "pvl is required to read PDS3 map tiles. "
            'Install the Moon optional dependencies with: pip install -e ".[moon]"'
        ) from exc


def _object(label: Any, name: str, *, parent: Any | None = None) -> Any | None:
    for container in (label, parent):
        if container is None:
            continue
        if name in container:
            return container[name]
        for _key, value in container.items():
            if hasattr(value, "items") and name in value:
                return value[name]
    return None


def _number(value: Any) -> float:
    raw = getattr(value, "value", value)
    return float(raw)


def _is_number(value: Any) -> bool:
    try:
        _number(value)
    except (TypeError, ValueError):
        return False
    return value is not None


def _optional_text(value: Any) -> str | None:
    return None if value is None else str(value)


def _dtype(sample_type: str, bits: int, path: Path) -> np.dtype[Any]:
    if bits % 8:
        raise DecodeError(f"{path}: SAMPLE_BITS = {bits} is not a whole number of bytes")
    prefix = _INTEGER_TYPES.get(sample_type) or _REAL_TYPES.get(sample_type)
    if prefix is None:
        raise DecodeError(f"{path}: SAMPLE_TYPE = {sample_type} is not supported")
    if bits == 8:
        prefix = prefix.replace(">", "|").replace("<", "|")
    return np.dtype(f"{prefix}{bits // 8}")


def _pointer(label: Any, path: Path) -> tuple[str | None, int]:
    """Data file name and byte offset of ``^IMAGE``.

    The pointer is at the top level or, in SLDEM2015 labels, inside the
    ``UNCOMPRESSED_FILE`` object together with its ``RECORD_BYTES``.
    """

    nested = [value for _key, value in label.items() if hasattr(value, "items")]
    holder = next((item for item in (label, *nested) if "^IMAGE" in item), None)
    if holder is None:
        raise DecodeError(f"{path} has no ^IMAGE pointer")
    pointer = holder["^IMAGE"]
    record_bytes = int(_number(holder.get("RECORD_BYTES", label.get("RECORD_BYTES", 1))))

    def offset_of(location: Any) -> int:
        units = str(getattr(location, "units", "") or "").upper()
        start = int(_number(location))
        return start - 1 if units == "BYTES" else (start - 1) * record_bytes

    if isinstance(pointer, str):
        return pointer, 0
    if isinstance(pointer, (list, tuple)) and pointer and isinstance(pointer[0], str):
        return pointer[0], offset_of(pointer[1]) if len(pointer) > 1 else 0
    return None, offset_of(pointer)


def _pixel_centres(
    projection: Any, lines: int, samples: int, resolution: float, path: Path
) -> tuple[np.ndarray, np.ndarray, str]:
    keys = (
        "MAXIMUM_LATITUDE", "MINIMUM_LATITUDE", "WESTERNMOST_LONGITUDE", "EASTERNMOST_LONGITUDE"
    )
    if all(_is_number(projection.get(key)) for key in keys):
        north, south, west, east = (_number(projection[key]) for key in keys)
        if east < west:
            east += 360.0
        tolerance = 1e-6
        if (
            abs((north - south) * resolution - lines) < tolerance * lines
            and abs((east - west) * resolution - samples) < tolerance * samples
        ):
            lat = north - (np.arange(lines) + 0.5) / resolution
            lon = west + (np.arange(samples) + 0.5) / resolution
            return lat, lon, "bounding_box"
    try:
        line_offset = _number(projection["LINE_PROJECTION_OFFSET"])
        sample_offset = _number(projection["SAMPLE_PROJECTION_OFFSET"])
    except KeyError as exc:
        raise DecodeError(
            f"{path}: the label gives neither a consistent bounding box nor projection offsets"
        ) from exc
    centre_lat = _number(projection.get("CENTER_LATITUDE", 0.0))
    centre_lon = _number(projection.get("CENTER_LONGITUDE", 0.0))
    lat = centre_lat + (line_offset - np.arange(lines)) / resolution
    lon = centre_lon + (np.arange(samples) - sample_offset) / resolution
    return lat, lon, "projection_offset"


__all__ = ["Pds3MapImage", "metres_per_unit", "read_pds3_map_label"]
