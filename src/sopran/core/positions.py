"""Positions of observers (spacecraft, landers, surface points) with their frame and origin.

A :class:`Positions` records what a position means, not only its numbers: the
coordinate frame, the body its vectors start from, the time scale of its times and
the definition of the point (the spacecraft, a landing site, a sub-satellite
point, an instrument footprint). Matching observations of several platforms
converts all positions to one frame through :class:`~sopran.frames.FrameContext`
and records these properties with the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from sopran.core.errors import FrameTransformError
from sopran.core.schema import VariableSchema
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    from sopran.core.data import SopranArray
    from sopran.frames import FrameContext

#: Mean lunar radius in km (IAU/IAG), used for surface sites without a height model.
MOON_RADIUS_KM = 1737.4
PositionDefinition = Literal[
    "spacecraft", "landing_site", "surface_point", "subsatellite_point", "footprint"
]
POSITION_DEFINITIONS: tuple[PositionDefinition, ...] = (
    "spacecraft",
    "landing_site",
    "surface_point",
    "subsatellite_point",
    "footprint",
)
_LENGTH_TO_KM = {"km": 1.0, "m": 1.0e-3}


@dataclass(frozen=True, eq=False)
class Positions:
    """Cartesian positions in km with frame, origin, time scale and definition.

    ``times`` are UTC ``datetime64[ns]`` sorted in increasing order and ``xyz_km``
    has one row per time. A *fixed* position (``fixed=True``) has no times and one
    row valid at every time, such as a landing site in a body-fixed frame.
    Rows with NaN mark times without a known position.
    """

    name: str
    times: np.ndarray
    xyz_km: np.ndarray
    frame: str
    origin: str
    definition: PositionDefinition = "spacecraft"
    fixed: bool = False
    time_scale: str = "utc"
    description: str = ""
    source_files: tuple[str, ...] = field(default=())

    def __post_init__(self) -> None:
        from sopran.frames import normalize_frame

        if self.definition not in POSITION_DEFINITIONS:
            raise ValueError(
                f"definition must be one of {', '.join(POSITION_DEFINITIONS)}; "
                f"got {self.definition!r}"
            )
        xyz = np.asarray(self.xyz_km, dtype=float).reshape(-1, 3)
        times = np.asarray(self.times, dtype="datetime64[ns]").reshape(-1)
        if self.fixed:
            if xyz.shape[0] != 1 or times.size:
                raise ValueError("A fixed position has one row and no times")
        else:
            if xyz.shape[0] != times.size:
                raise ValueError(
                    f"{self.name}: {times.size} times but {xyz.shape[0]} position rows"
                )
            if np.isnat(times).any():
                raise ValueError(f"{self.name}: position times contain NaT")
            order = np.argsort(times, kind="stable")
            times = times[order]
            xyz = xyz[order]
        object.__setattr__(self, "xyz_km", xyz)
        object.__setattr__(self, "times", times)
        object.__setattr__(self, "frame", normalize_frame(self.frame))
        object.__setattr__(self, "origin", str(self.origin).strip().upper())

    @classmethod
    def from_array(
        cls,
        array: SopranArray,
        *,
        name: str | None = None,
        definition: PositionDefinition | None = None,
        origin: str | None = None,
    ) -> Positions:
        """Positions from a ``(time, component)`` array in km or m with a frame.

        Components are taken by their ``x``/``y``/``z`` labels when the array has
        them. ``definition`` defaults to the array's ``position_definition``
        attribute, else ``"spacecraft"``.
        """

        from sopran.frames import _FRAME_ORIGINS, normalize_frame

        data = array.to_xarray()
        if tuple(data.dims) != ("time", "component") or data.shape[-1] != 3:
            raise ValueError(
                f"{array.name}: positions need dims ('time', 'component') with 3 components; "
                f"got {tuple(data.dims)} {data.shape}"
            )
        units = str(data.attrs.get("units") or array.schema.units or "").strip().lower()
        if units not in _LENGTH_TO_KM:
            raise ValueError(f"{array.name}: position units must be km or m; got {units!r}")
        frame = data.attrs.get("frame") or array.schema.frame
        if not frame:
            raise FrameTransformError(f"{array.name}: positions have no frame")
        frame = normalize_frame(str(frame))
        resolved_origin = origin or data.attrs.get("origin") or _FRAME_ORIGINS.get(frame)
        if resolved_origin is None:
            raise FrameTransformError(
                f"{array.name}: the origin of positions in {frame} is unknown; pass origin="
            )
        values = np.asarray(data.values, dtype=float)
        if "component" in data.coords:
            labels = [str(label).strip().lower() for label in data.coords["component"].values]
            if sorted(labels) != ["x", "y", "z"]:
                raise ValueError(
                    f"{array.name}: position components must be labelled x, y, z; got {labels}"
                )
            values = values[:, [labels.index(axis) for axis in ("x", "y", "z")]]
        time_scale = array.schema.time_scale or data.attrs.get("time_scale") or "utc"
        return cls(
            name=name or array.name,
            times=data.coords["time"].values,
            xyz_km=values * _LENGTH_TO_KM[units],
            frame=frame,
            origin=str(resolved_origin),
            definition=definition or data.attrs.get("position_definition") or "spacecraft",
            time_scale=str(time_scale).lower(),
            description=array.schema.description,
            source_files=tuple(str(path) for path in array.files),
        )

    @classmethod
    def surface_site(
        cls,
        name: str,
        *,
        latitude_deg: float,
        longitude_deg: float,
        height_km: float = 0.0,
        radius_km: float = MOON_RADIUS_KM,
        frame: str = "MOON_ME",
        definition: PositionDefinition = "landing_site",
        description: str = "",
    ) -> Positions:
        """A fixed point on the Moon from planetocentric latitude and east longitude."""

        if not -90.0 <= latitude_deg <= 90.0:
            raise ValueError("latitude_deg must lie in [-90, 90]")
        radius = radius_km + height_km
        lat = np.deg2rad(latitude_deg)
        lon = np.deg2rad(longitude_deg)
        xyz = radius * np.array(
            [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]
        )
        site = f"lat {latitude_deg:g} deg, east lon {longitude_deg:g} deg, radius {radius:g} km"
        return cls(
            name=name,
            times=np.empty(0, dtype="datetime64[ns]"),
            xyz_km=xyz.reshape(1, 3),
            frame=frame,
            origin="MOON",
            definition=definition,
            fixed=True,
            description=description or site,
        )

    def at(self, times: Any, *, max_gap: str | timedelta | None = None) -> np.ndarray:
        """Positions at ``times`` (``(n, 3)`` km), linearly interpolated in this frame.

        Interpolation uses only neighbouring samples at most ``max_gap`` apart
        (default: twice the median sample spacing); other times give NaN.
        """

        targets = np.asarray(times, dtype="datetime64[ns]").reshape(-1)
        if self.fixed:
            return np.repeat(self.xyz_km, targets.size, axis=0)
        out = np.full((targets.size, 3), np.nan)
        if self.times.size == 0 or targets.size == 0:
            return out
        # Neighbours are taken in the original series, so a NaN row between two valid
        # rows stays a gap instead of being bridged.
        stamps = self.times.astype("int64")
        finite = np.all(np.isfinite(self.xyz_km), axis=1)
        gap = _max_gap_ns(stamps, max_gap)
        valid = ~np.isnat(targets)
        query = np.where(valid, targets.astype("int64"), 0)
        right = np.searchsorted(stamps, query, side="left")
        clipped = np.minimum(right, stamps.size - 1)
        exact = valid & (right < stamps.size) & (stamps[clipped] == query)
        index = np.flatnonzero(exact)
        out[index] = self.xyz_km[right[index]]
        inner = valid & ~exact & (right > 0) & (right < stamps.size)
        index = np.flatnonzero(inner)
        if index.size:
            left = right[index] - 1
            upper = right[index]
            span = stamps[upper] - stamps[left]
            usable = (span <= gap) & finite[left] & finite[upper]
            index, left, upper, span = index[usable], left[usable], upper[usable], span[usable]
            weight = ((query[index] - stamps[left]) / span)[:, None]
            out[index] = self.xyz_km[left] * (1.0 - weight) + self.xyz_km[upper] * weight
        return out

    def to_frame(
        self,
        frame: str,
        *,
        context: FrameContext | None = None,
        times: Any | None = None,
    ) -> Positions:
        """These positions in ``frame``, moving the origin when the frame implies one.

        A fixed position stays fixed in its own frame only; converting it needs
        ``times`` and gives positions at those times.
        """

        from sopran.frames import _FRAME_ORIGINS, FrameContext, normalize_frame

        target = normalize_frame(frame)
        target_origin = _FRAME_ORIGINS.get(target, self.origin)
        if target == self.frame:
            if target_origin != self.origin:
                raise FrameTransformError(
                    f"{self.name}: positions from {self.origin} cannot be relabelled as "
                    f"{target} positions from {target_origin} without a frame change"
                )
            return self
        if self.fixed:
            if times is None:
                raise FrameTransformError(
                    f"{self.name} is fixed in {self.frame}; pass times= to express it in {target}"
                )
            return self._materialize(times).to_frame(target, context=context)
        if self.times.size == 0:
            return Positions(
                name=self.name,
                times=self.times,
                xyz_km=np.empty((0, 3)),
                frame=target,
                origin=target_origin,
                definition=self.definition,
                time_scale=self.time_scale,
                description=self.description,
                source_files=self.source_files,
            )
        transformed = (context or FrameContext()).transform_array(self.to_array(), target)
        data = transformed.to_xarray()
        return Positions(
            name=self.name,
            times=data.coords["time"].values,
            xyz_km=np.asarray(data.values, dtype=float),
            frame=target,
            origin=str(data.attrs.get("origin") or target_origin),
            definition=self.definition,
            time_scale=self.time_scale,
            description=self.description,
            source_files=self.source_files,
        )

    def _materialize(self, times: Any) -> Positions:
        stamps = np.unique(np.asarray(times, dtype="datetime64[ns]").reshape(-1))
        stamps = stamps[~np.isnat(stamps)]
        return Positions(
            name=self.name,
            times=stamps,
            xyz_km=np.repeat(self.xyz_km, stamps.size, axis=0),
            frame=self.frame,
            origin=self.origin,
            definition=self.definition,
            time_scale=self.time_scale,
            description=self.description,
            source_files=self.source_files,
        )

    def to_array(self) -> SopranArray:
        """These positions as a ``(time, component)`` SopranArray in km."""

        import xarray as xr

        from sopran.core.data import SopranArray

        if self.fixed or self.times.size == 0:
            raise ValueError(f"{self.name}: a fixed or empty position has no time series")
        start = self.times[0].astype("datetime64[us]").item()
        stop = (self.times[-1] + np.timedelta64(1, "us")).astype("datetime64[us]").item()
        schema = VariableSchema(
            self.name,
            ("time", "component"),
            "km",
            frame=self.frame,
            description=self.description,
        )
        data = xr.DataArray(
            self.xyz_km,
            dims=("time", "component"),
            coords={"time": self.times, "component": ["x", "y", "z"]},
            name=self.name,
            attrs={
                "units": "km",
                "frame": self.frame,
                "origin": self.origin,
                "time_scale": self.time_scale,
                "position_definition": self.definition,
            },
        )
        return SopranArray(
            self.name,
            TimeRange(start, stop),
            schema,
            xr=data,
        )

    def metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "name": self.name,
            "frame": self.frame,
            "origin": self.origin,
            "definition": self.definition,
            "fixed": self.fixed,
            "time_scale": self.time_scale,
            "units": "km",
            "description": self.description,
            "source_files": list(self.source_files),
        }
        if self.fixed:
            metadata["xyz_km"] = [float(value) for value in self.xyz_km[0]]
        else:
            metadata["samples"] = int(self.times.size)
        return metadata


def _max_gap_ns(sample_times: np.ndarray, max_gap: str | timedelta | None) -> float:
    if max_gap is not None:
        from sopran.core.alignment import _parse_duration

        return _parse_duration(max_gap).total_seconds() * 1e9
    if sample_times.size < 2:
        return 0.0
    return float(2.0 * np.median(np.diff(sample_times)))


__all__ = ["MOON_RADIUS_KM", "POSITION_DEFINITIONS", "PositionDefinition", "Positions"]
