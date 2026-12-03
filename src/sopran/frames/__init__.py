from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Literal, cast

from sopran.core.errors import FrameTransformError
from sopran.core.time import normalize_time_scale, spice_utc_string

_FRAME_ALIASES = {
    "GSE": "GSE",
    "GSM": "GSM",
    "MOON_ME": "MOON_ME",
    "MOONME": "MOON_ME",
    "SSE": "SSE",
}
#: Origin that SOPRAN position vectors in each frame are measured from. SPICE frames
#: define axes only; SOPRAN products label positions as geocentric (GSE, GSM, SM) or
#: selenocentric (SSE, SEL, Moon body-fixed), so a change between these groups moves
#: the origin as well as rotating the axes.
_FRAME_ORIGINS = {
    "GSE": "EARTH",
    "GSM": "EARTH",
    "SM": "EARTH",
    "SSE": "MOON",
    "SEL": "MOON",
    "MOON_ME": "MOON",
    "MOON_PA": "MOON",
    "MOON_ME_DE421": "MOON",
    "MOON_PA_DE421": "MOON",
    "IAU_MOON": "MOON",
}
#: Length units of position vectors, as factors to kilometres.
_LENGTH_UNITS_KM = {"km": 1.0, "m": 1.0e-3}
#: Length units that mark positions but have no fixed kilometre factor here.
_OTHER_LENGTH_UNITS = {"re", "r_e", "rm", "r_m", "rl", "r_l", "au"}
#: SPICE frame kernel shipped with SOPRAN that defines SSE and GSE (and the ecliptic
#: of date they use); loaded automatically when a transform involves them.
SOPRAN_FRAME_KERNEL = Path(__file__).with_name("sopran_frames.tf")
_SOPRAN_SPICE_FRAMES = frozenset({"SSE", "GSE", "SOPRAN_ECLIPDATE"})
#: Frames SPICE knows without mission kernels: built-in frames, the NAIF generic lunar
#: frame kernels (``moon_spice_kernels``) and SOPRAN's own kernel.
_SPICE_FRAMES = frozenset(
    {
        "J2000",
        "ECLIPJ2000",
        "IAU_EARTH",
        "IAU_MOON",
        "MOON_ME",
        "MOON_PA",
        "MOON_ME_DE421",
        "MOON_PA_DE421",
        *_SOPRAN_SPICE_FRAMES,
    }
)
#: Product labels that name no single frame definition; transforms refuse them.
_UNDEFINED_FRAME_LABELS = frozenset({"SEL", "MOON_BODY_FIXED"})
_KNOWN_BACKENDS = ("spiceypy", "astropy", "spacepy")
_IMPLEMENTED_BACKENDS = ("identity", "spiceypy")
_PLANNED_BACKENDS = ("astropy", "spacepy")


@contextmanager
def spice_kernel_context(spiceypy: Any, kernels: Sequence[str | Path]) -> Iterator[None]:
    """Load kernels for one operation and restore their prior load counts."""

    loaded: list[str] = []
    seen: set[str] = set()
    try:
        for kernel in kernels:
            path = str(kernel)
            if path in seen:
                continue
            spiceypy.furnsh(path)
            loaded.append(path)
            seen.add(path)
        yield
    finally:
        unload = getattr(spiceypy, "unload", None)
        if unload is not None:
            for path in reversed(loaded):
                try:
                    unload(path)
                except Exception:
                    reset = getattr(spiceypy, "reset", None)
                    if reset is not None:
                        reset()


@dataclass(frozen=True)
class FrameTransformPlan:
    source_frame: str
    target_frame: str
    backend: str
    time_scale: str
    spice_kernels: tuple[Path, ...] = ()
    status: str = "planned"

    def metadata(self) -> dict[str, Any]:
        return {
            "source_frame": self.source_frame,
            "target_frame": self.target_frame,
            "backend": self.backend,
            "time_scale": self.time_scale,
            "spice_kernels": [_kernel_label(path) for path in self.spice_kernels],
            "status": self.status,
            "backend_available": _backend_available(self.backend),
        }


@dataclass(frozen=True)
class FrameContext:
    """Coordinate-frame context for SOPRAN products.

    Transforms are delegated to established libraries and recorded as provenance.
    Identity transforms need no backend; other frame pairs use SPICE through
    ``spiceypy`` with the kernels given in ``spice_kernels``. ``time_scale`` names
    the time scale of the input times (``utc``, ``tdb`` or ``tt``).

    Arrays are rotated as free vectors. Position arrays (length units) are also
    moved to the origin of the target frame when it differs from their own, for
    example from geocentric GSE to selenocentric SSE; this needs a planetary
    ephemeris kernel. GSE, GSM and SM conversions among themselves are planned for
    ``spacepy`` and raise :class:`FrameTransformError` until then.
    """

    spice_kernels: tuple[str | Path, ...] = ()
    time_scale: str = "utc"
    default_backend: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "spice_kernels",
            tuple(Path(path) for path in self.spice_kernels),
        )
        object.__setattr__(self, "time_scale", normalize_time_scale(self.time_scale))

    def metadata(self) -> dict[str, Any]:
        return {
            "time_scale": self.time_scale,
            "spice_kernels": [path.as_posix() for path in self._spice_kernels],
            "available_backends": _backend_versions(),
            "implemented_backends": _implemented_backend_versions(),
            "planned_backends": _planned_backend_versions(),
        }

    @property
    def _spice_kernels(self) -> tuple[Path, ...]:
        return cast(tuple[Path, ...], self.spice_kernels)

    def plan(
        self,
        source_frame: str,
        target_frame: str,
        *,
        backend: str | None = None,
    ) -> FrameTransformPlan:
        source = normalize_frame(source_frame)
        target = normalize_frame(target_frame)
        selected_backend = "identity" if source == target else backend or self.default_backend
        if selected_backend is None:
            selected_backend = _default_backend_for(source, target)
        kernels = self._spice_kernels
        if (
            selected_backend == "spiceypy"
            and {source, target} & _SOPRAN_SPICE_FRAMES
            and SOPRAN_FRAME_KERNEL not in kernels
        ):
            kernels = (*kernels, SOPRAN_FRAME_KERNEL)
        return FrameTransformPlan(
            source_frame=source,
            target_frame=target,
            backend=selected_backend,
            time_scale=self.time_scale,
            spice_kernels=kernels,
            status=_transform_plan_status(source, target, selected_backend),
        )

    def transform_array(
        self,
        array: Any,
        target_frame: str,
        *,
        source_frame: str | None = None,
        backend: str | None = None,
    ) -> Any:
        from sopran.core.data import SopranArray

        if not isinstance(array, SopranArray):
            raise TypeError("FrameContext.transform_array() expects a SopranArray")
        source = source_frame or array.schema.frame or _array_frame(array)
        if source is None:
            raise FrameTransformError(
                f"Source frame is required to transform {array.name} to {target_frame}"
            )
        plan = self.plan(source, target_frame, backend=backend)
        if plan.source_frame != plan.target_frame:
            return _vector_array_transform(array, self, plan, backend=backend)
        return _identity_transform(array, plan)

    def transform_vectors(
        self,
        vectors: Any,
        *,
        times: Any,
        source_frame: str,
        target_frame: str,
        backend: str | None = None,
        missing: Literal["error", "nan"] = "error",
    ) -> Any:
        """Transform one or more 3-D vectors between coordinate frames.

        Non-identity transforms are delegated to SPICE through spiceypy. SPICE
        kernels must already be supplied through ``FrameContext(spice_kernels=...)``.
        """

        import numpy as np

        source = normalize_frame(source_frame)
        target = normalize_frame(target_frame)
        arr = np.asarray(vectors, dtype=float)
        if arr.shape == (3,):
            input_was_vector = True
            flat = arr.reshape(1, 3)
        elif arr.ndim >= 2 and arr.shape[-1] == 3:
            input_was_vector = False
            flat = arr.reshape(-1, 3)
        else:
            raise ValueError("vectors must have shape (3,), (n, 3), or (..., 3)")

        if source == target:
            out = flat.copy().reshape(arr.shape)
            return out.reshape(3) if input_was_vector else out

        plan = self.plan(source, target, backend=backend)
        undefined = sorted({source, target} & _UNDEFINED_FRAME_LABELS)
        if undefined:
            raise FrameTransformError(
                f"{', '.join(undefined)} names no single frame definition, so {source} -> "
                f"{target} cannot be computed. Relabel the data with its defining frame "
                "(for example MOON_ME or MOON_PA) first."
            )
        if plan.backend != "spiceypy":
            raise FrameTransformError(
                f"Frame transform requires a vector backend for {source} -> {target}; "
                f"selected backend is {plan.backend!r}"
            )

        time_values = _vector_transform_times(times, flat.shape[0])
        if missing not in {"error", "nan"}:
            raise ValueError("missing must be 'error' or 'nan'")
        transformed = _transform_vectors_spice(
            flat,
            time_values,
            plan,
            missing=missing,
        )
        out = transformed.reshape(arr.shape)
        return out.reshape(3) if input_was_vector else out


def normalize_frame(frame: str) -> str:
    normalized = str(frame).strip().replace("-", "_").replace(" ", "_").upper()
    return _FRAME_ALIASES.get(normalized, normalized)


def _identity_transform(array: Any, plan: FrameTransformPlan) -> Any:
    from sopran.core.data import SopranArray

    xr_array = array.to_xarray()
    transformed = xr_array.copy(deep=False) if hasattr(xr_array, "copy") else xr_array
    attrs = dict(getattr(transformed, "attrs", {}))
    attrs["frame"] = plan.target_frame
    attrs["frame_transform"] = plan.metadata()
    if hasattr(transformed, "attrs"):
        transformed.attrs = attrs
    return SopranArray(
        name=array.name,
        time=array.time,
        schema=replace(array.schema, frame=plan.target_frame),
        files=array.files,
        operations=(
            *array.operations,
            {
                "operation": "frame_transform",
                "parameters": plan.metadata(),
            },
        ),
        xr=transformed,
    )


def _vector_array_transform(
    array: Any,
    context: FrameContext,
    plan: FrameTransformPlan,
    *,
    backend: str | None,
) -> Any:
    from sopran.core.data import SopranArray

    if not isinstance(array, SopranArray):
        raise TypeError("FrameContext.transform_array() expects a SopranArray")
    xr_array = array.to_xarray()
    dims = tuple(getattr(xr_array, "dims", ()))
    if not dims or dims[-1] != "component":
        raise FrameTransformError(
            f"Frame transform is implemented only for vector arrays with a component axis: "
            f"{plan.source_frame} -> {plan.target_frame}"
        )
    values = getattr(xr_array, "values", None)
    value_shape = tuple(getattr(values, "shape", ()))
    if values is None or not value_shape or value_shape[-1] != 3:
        raise FrameTransformError(
            "Frame transform expects three vector components: "
            f"{plan.source_frame} -> {plan.target_frame}"
        )
    if "time" not in getattr(xr_array, "coords", {}):
        raise FrameTransformError(
            f"Frame transform requires time coordinates: {plan.source_frame} -> {plan.target_frame}"
        )
    times = xr_array.coords["time"].values
    source_attrs = dict(getattr(xr_array, "attrs", {}))
    units = array.schema.units or source_attrs.get("units")
    origins = _position_origins(units, source_attrs, plan)
    transformed_values = context.transform_vectors(
        values,
        times=times,
        source_frame=plan.source_frame,
        target_frame=plan.target_frame,
        backend=backend,
    )
    parameters = plan.metadata()
    if origins is not None:
        source_origin, target_origin = origins
        shifted = source_origin != target_origin
        if shifted:
            km_per_unit = _LENGTH_UNITS_KM[str(units).strip().lower()]
            offsets = _origin_offsets_spice(times, source_origin, target_origin, plan)
            transformed_values = transformed_values + offsets / km_per_unit
        parameters["origin"] = {
            "source": source_origin,
            "target": target_origin,
            "shifted": shifted,
        }
    transformed = xr_array.copy(data=transformed_values)
    attrs = dict(getattr(transformed, "attrs", {}))
    attrs["frame"] = plan.target_frame
    attrs["frame_transform"] = parameters
    if origins is not None:
        attrs["origin"] = origins[1]
    transformed.attrs = attrs
    return SopranArray(
        name=array.name,
        time=array.time,
        schema=replace(array.schema, frame=plan.target_frame),
        files=array.files,
        operations=(
            *array.operations,
            {
                "operation": "frame_transform",
                "parameters": parameters,
            },
        ),
        xr=transformed,
    )


def _position_origins(
    units: object,
    attrs: dict[str, Any],
    plan: FrameTransformPlan,
) -> tuple[str, str] | None:
    """Return the source and target origins of a position array, or None for free vectors.

    Arrays in length units are positions. Their origin is ``attrs["origin"]`` when
    given, else the origin SOPRAN uses for the source frame. The target keeps the
    source origin unless the target frame implies one.
    """

    unit = str(units).strip().lower() if units is not None else ""
    if unit not in _LENGTH_UNITS_KM and unit not in _OTHER_LENGTH_UNITS:
        return None
    explicit = attrs.get("origin")
    source_origin = (
        str(explicit).strip().upper() if explicit else _FRAME_ORIGINS.get(plan.source_frame)
    )
    target_origin = _FRAME_ORIGINS.get(plan.target_frame, source_origin)
    if source_origin is None or target_origin is None:
        raise FrameTransformError(
            f"The origin of position vectors in {plan.source_frame} is unknown, so the "
            f"transform to {plan.target_frame} cannot tell whether the origin moves. "
            "Set attrs['origin'] (for example 'EARTH' or 'MOON') on the array."
        )
    if source_origin != target_origin and unit not in _LENGTH_UNITS_KM:
        raise FrameTransformError(
            f"Moving position vectors from {source_origin} to {target_origin} needs "
            f"units of km or m; got {units!r}."
        )
    return source_origin, target_origin


def _origin_offsets_spice(
    times: Any,
    source_origin: str,
    target_origin: str,
    plan: FrameTransformPlan,
) -> Any:
    """Position of ``source_origin`` relative to ``target_origin`` in the target frame, km."""

    import numpy as np

    try:
        import spiceypy
    except ImportError as exc:
        raise FrameTransformError(
            f"Moving positions from {source_origin} to {target_origin} needs spiceypy "
            "and a planetary ephemeris kernel."
        ) from exc
    time_values = tuple(np.asarray(times).reshape(-1))
    offsets = np.empty((len(time_values), 3), dtype=float)
    try:
        with spice_kernel_context(spiceypy, plan.spice_kernels):
            for index, time_value in enumerate(time_values):
                et = _spice_et(spiceypy, time_value, plan.time_scale)
                position, _light_time = spiceypy.spkpos(
                    source_origin, et, plan.target_frame, "NONE", target_origin
                )
                offsets[index, :] = np.asarray(position, dtype=float)
    except Exception as exc:
        raise FrameTransformError(
            f"SPICE could not place {source_origin} relative to {target_origin} in "
            f"{plan.target_frame}. Provide leapseconds, planetary ephemeris and frame kernels."
        ) from exc
    return offsets


def _array_frame(array: Any) -> str | None:
    try:
        attrs = getattr(array.to_xarray(), "attrs", {})
    except ValueError:
        return None
    frame = attrs.get("frame")
    return normalize_frame(str(frame)) if frame else None


def _backend_versions() -> dict[str, str | None]:
    return {name: _package_version(name) for name in _KNOWN_BACKENDS}


def _implemented_backend_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"identity": "built-in"}
    versions.update({name: _package_version(name) for name in _IMPLEMENTED_BACKENDS[1:]})
    return versions


def _planned_backend_versions() -> dict[str, str | None]:
    return {name: _package_version(name) for name in _PLANNED_BACKENDS}


def _kernel_label(path: Path) -> str:
    """Kernel path for provenance; SOPRAN's own kernel is named by its package path."""

    if path == SOPRAN_FRAME_KERNEL:
        return "package:sopran/frames/sopran_frames.tf"
    return path.as_posix()


def _transform_plan_status(source_frame: str, target_frame: str, backend: str) -> str:
    """``applied`` (identity), ``implemented``, ``needs_kernel_frame`` (a frame that only
    mission kernels define, such as a spacecraft frame), ``planned`` or ``unavailable``."""

    if source_frame == target_frame:
        return "applied"
    if {source_frame, target_frame} & _UNDEFINED_FRAME_LABELS:
        return "unavailable"
    if backend == "spiceypy" and not {source_frame, target_frame} <= _SPICE_FRAMES:
        return "needs_kernel_frame"
    if backend in _IMPLEMENTED_BACKENDS:
        return "implemented"
    if backend in _PLANNED_BACKENDS:
        return "planned"
    return "unavailable"


def _backend_available(backend: str) -> bool:
    if backend == "identity":
        return True
    if backend in _KNOWN_BACKENDS:
        return _package_version(backend) is not None
    return False


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _default_backend_for(source_frame: str, target_frame: str) -> str:
    geospace_frames = {"GSE", "GSM", "SM"}
    if source_frame in geospace_frames and target_frame in geospace_frames:
        return "spacepy"
    return "spiceypy"


def _vector_transform_times(times: Any, count: int) -> tuple[Any, ...]:
    if isinstance(times, str) or not hasattr(times, "__len__"):
        return tuple(times for _ in range(count))
    values = tuple(times)
    if len(values) == 1 and count != 1:
        return tuple(values[0] for _ in range(count))
    if len(values) != count:
        raise ValueError(f"times length {len(values)} does not match vector count {count}")
    return values


def _transform_vectors_spice(
    vectors: Any,
    times: tuple[Any, ...],
    plan: FrameTransformPlan,
    *,
    missing: Literal["error", "nan"],
) -> Any:
    import numpy as np

    try:
        import spiceypy
    except ImportError as exc:
        raise FrameTransformError(
            f"SPICE frame transform is unavailable for {plan.source_frame} -> {plan.target_frame}; "
            "install spiceypy and provide required kernels."
        ) from exc

    try:
        with spice_kernel_context(spiceypy, plan.spice_kernels):
            out = np.empty_like(vectors, dtype=float)
            for index, (vector, time_value) in enumerate(
                zip(vectors, times, strict=True)
            ):
                try:
                    et = _spice_et(spiceypy, time_value, plan.time_scale)
                    matrix = np.asarray(
                        spiceypy.pxform(plan.source_frame, plan.target_frame, et)
                    )
                    out[index, :] = matrix @ np.asarray(vector, dtype=float)
                except Exception as exc:
                    if missing == "nan":
                        out[index, :] = np.nan
                        reset = getattr(spiceypy, "reset", None)
                        if reset is not None:
                            reset()
                        continue
                    raise FrameTransformError(
                        f"SPICE frame transform failed for {plan.source_frame} -> "
                        f"{plan.target_frame}. Provide compatible SPICE kernels "
                        "including time and frame kernels."
                    ) from exc
            return out
    except FrameTransformError:
        raise
    except Exception as exc:
        raise FrameTransformError(
            f"SPICE kernel loading failed for {plan.source_frame} -> "
            f"{plan.target_frame}."
        ) from exc


def _time_to_utc_string(value: Any) -> str:
    return spice_utc_string(value)


def _spice_et(spiceypy: Any, value: Any, time_scale: str) -> float:
    """Convert one input time in ``time_scale`` to SPICE ephemeris time (TDB seconds)."""

    text = _time_to_utc_string(value)
    if time_scale == "utc":
        return float(spiceypy.utc2et(text))
    label = {"tdb": "TDB", "tt": "TDT"}[time_scale]
    calendar = text[: -len(" UTC")] if text.endswith(" UTC") else text
    return float(spiceypy.str2et(f"{calendar} {label}"))


# Imported last: the kernel helpers use the Store layer, which imports nothing from here.
from sopran.frames.kernels import (  # noqa: E402
    MOON_SPICE_KERNELS,
    moon_spice_kernel_plan,
    moon_spice_kernels,
)

__all__ = [
    "MOON_SPICE_KERNELS",
    "SOPRAN_FRAME_KERNEL",
    "FrameContext",
    "FrameTransformPlan",
    "moon_spice_kernel_plan",
    "moon_spice_kernels",
    "normalize_frame",
]
