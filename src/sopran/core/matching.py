"""Match observations of several platforms in time and space, row by row.

:func:`match` takes reference times (an observation, a time grid or plain
times) and a source observation, finds for each reference time the source sample
it is compared with, and records for every row the source time, the time
difference, the positions of both observers in one frame, their distance and a
reason: ``matched`` or why the row has no usable source value. Unlike resampling,
nothing is interpolated in the measured values and every reference time is kept.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from sopran.core.availability import MISSING_REASONS
from sopran.core.schema import INTEGRATION_COORD, time_reference_offsets

if TYPE_CHECKING:
    from sopran.core.data import SopranArray
    from sopran.core.positions import Positions
    from sopran.frames import FrameContext

MatchMethod = Literal["nearest", "containing"]
MatchReason = Literal[
    "matched",
    "missing_value",
    "no_sample",
    "no_position",
    "beyond_distance",
    "not_downloaded",
    "not_in_archive",
    "outside_coverage",
    "no_records",
    "manual_acquisition",
]
MATCH_REASONS: tuple[str, ...] = (
    "matched",
    "missing_value",
    "no_sample",
    "no_position",
    "beyond_distance",
    *MISSING_REASONS,
)
_NAT = np.datetime64("NaT", "ns")


@dataclass(frozen=True, eq=False)
class MatchResult:
    """One row per reference time with the matched source sample and its provenance.

    Columns: ``reference_time``; ``source_time`` (NaT without a source sample);
    ``dt_seconds`` (source minus reference); ``source_index`` (row of the sample
    in the source array, -1 without one); ``source_start``/``source_stop`` for
    ``method="containing"``; one column per source value component; with
    positions, ``position_time``, ``reference_{x,y,z}_km``, ``source_{x,y,z}_km``
    in ``frame`` and ``distance_km``; and ``reason``. Values are filled whenever a
    source sample was found, so rows rejected only by distance keep them;
    ``reason == "matched"`` selects the accepted rows.
    """

    columns: dict[str, np.ndarray]
    value_columns: tuple[str, ...]
    parameters: dict[str, Any] = field(default_factory=dict)

    @property
    def reasons(self) -> np.ndarray:
        return self.columns["reason"]

    @property
    def matched(self) -> np.ndarray:
        return cast(np.ndarray, self.columns["reason"] == "matched")

    def __len__(self) -> int:
        return int(self.columns["reference_time"].size)

    def reason_counts(self) -> dict[str, int]:
        values, counts = np.unique(self.columns["reason"].astype(str), return_counts=True)
        return {str(value): int(count) for value, count in zip(values, counts, strict=True)}

    def metadata(self) -> dict[str, Any]:
        return {
            **self.parameters,
            "value_columns": list(self.value_columns),
            "rows": len(self),
            "reasons": self.reason_counts(),
        }

    def to_pandas(self) -> Any:
        import pandas as pd

        frame = pd.DataFrame({name: values for name, values in self.columns.items()})
        frame.attrs["sopran_match"] = self.metadata()
        return frame

    def to_polars(self) -> Any:
        import polars as pl

        return pl.DataFrame({name: values for name, values in self.columns.items()})

    def write_parquet(self, path: str | Path) -> Path:
        """Write the rows with the match parameters as Parquet key-value metadata."""

        import pyarrow as pa
        import pyarrow.parquet as pq

        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pandas(self.to_pandas(), preserve_index=False)
        metadata = dict(table.schema.metadata or {})
        metadata[b"sopran_match"] = json.dumps(self.metadata(), default=str).encode("utf-8")
        pq.write_table(table.replace_schema_metadata(metadata), output)
        return output

    def write_dataset(
        self,
        store: Any,
        dataset_id: str,
        *,
        layer: str = "features",
        mission: str = "analysis",
        instrument: str = "matching",
        product: str | None = None,
        overwrite: bool = False,
        description: str = "",
    ) -> Any:
        """Store the rows as a dataset whose manifest records the match parameters."""

        from sopran.core.schema import InstrumentSchema, VariableSchema
        from sopran.core.store_sources import split_store_source_files
        from sopran.core.time import TimeRange

        metadata = self.metadata()
        inputs = list(metadata.pop("source_files", ()))
        for key in ("reference_position", "source_position"):
            if key in metadata:
                position = dict(metadata[key])
                paths = tuple(position.pop("source_files"))
                local, external = split_store_source_files(Path(store.root), paths)
                position.update(source_files=list(local), external_source_files=list(external))
                metadata[key] = position
                inputs.extend(paths)
        if metadata.get("frame_context") is not None:
            context = dict(metadata["frame_context"])
            kernels = tuple(context.pop("spice_kernels", ()))
            local, external = split_store_source_files(Path(store.root), kernels)
            context.update(spice_kernels=list(local), external_kernels=list(external))
            metadata["frame_context"] = context
            inputs.extend(kernels)
        times = self.columns["reference_time"]
        if times.size == 0:
            raise ValueError("Cannot store an empty match result")
        start = times.min().astype("datetime64[us]").item()
        stop = (times.max() + np.timedelta64(1, "us")).astype("datetime64[us]").item()
        units = self.parameters.get("units") or {}
        variables = tuple(
            VariableSchema(name, ("time",), units.get(name), description="Match column.")
            for name in self.columns
        )
        schema = InstrumentSchema(mission, instrument, variables)
        return store.write_parquet_dataset(
            dataset_id=dataset_id,
            layer=layer,
            mission=mission,
            instrument=instrument,
            product=product or dataset_id.rsplit(".", 1)[-1],
            schema=schema,
            time_coverage=TimeRange(start, stop),
            frame=self.to_polars(),
            source_files=tuple(dict.fromkeys(inputs)),
            overwrite=overwrite,
            producer="sopran.match",
            provenance={"pipeline": {"source": "sopran.match", "stages": ["match"]}},
            parameters={"match": metadata, "description": description},
        )


def match(
    reference: Any,
    source: SopranArray,
    *,
    tolerance: str | timedelta | None = None,
    method: MatchMethod = "nearest",
    reference_position: Positions | None = None,
    source_position: Positions | None = None,
    frame: str | None = None,
    max_distance_km: float | None = None,
    position_max_gap: str | timedelta | None = None,
    context: FrameContext | None = None,
) -> MatchResult:
    """Match each reference time with one ``source`` sample and record why rows fail.

    ``reference`` is a SopranArray (its times), a :class:`~sopran.core.alignment.TimeBins`
    (bin centres) or a sequence of times. ``method="nearest"`` takes the nearest
    source sample with a finite value within ``tolerance``. ``method="containing"``
    takes the source sample whose integration interval contains the reference
    time; the interval comes from the ``integration_time`` coordinate or the
    schema's ``integration_seconds`` and ``time_reference``.

    With ``reference_position`` and ``source_position`` both observers are
    expressed in ``frame`` (default: the reference position's frame) and evaluated
    at the same instant, ``position_time`` (the selected sample's time, or the
    reference time without one); ``distance_km`` is their separation then. Rows
    farther than ``max_distance_km`` get ``beyond_distance``. All times are UTC;
    other time scales raise ``ValueError``.

    Reasons: ``matched``; ``missing_value`` (a sample exists but its value is NaN);
    ``no_sample`` (the source has data around but none within the tolerance or
    interval); ``no_position``; ``beyond_distance``; or the source's missing
    reason for that time (``not_downloaded``, ``not_in_archive``, ...).
    """

    if method not in ("nearest", "containing"):
        raise ValueError("method must be 'nearest' or 'containing'")
    if method == "nearest" and tolerance is None:
        raise ValueError("method='nearest' requires tolerance=")
    if (reference_position is None) != (source_position is None):
        raise ValueError("Pass both reference_position and source_position, or neither")
    ref_times = _reference_times(reference)
    data = source.to_xarray()
    if not data.dims or data.dims[0] != "time":
        raise ValueError(f"{source.name}: the first dimension must be 'time'")
    _require_utc(source.name, source.schema.time_scale or data.attrs.get("time_scale"))
    reference_schema = getattr(reference, "schema", None)
    if hasattr(reference, "to_xarray"):
        _require_utc(
            str(getattr(reference, "name", "reference")),
            getattr(reference_schema, "time_scale", None)
            or reference.to_xarray().attrs.get("time_scale"),
        )
    for positions in (reference_position, source_position):
        if positions is not None:
            _require_utc(positions.name, positions.time_scale)

    raw_times = np.asarray(data.coords["time"].values, dtype="datetime64[ns]")
    values, value_columns = _value_matrix(source.name, data)
    clash = sorted(set(value_columns) & _RESERVED_COLUMNS)
    if clash:
        raise ValueError(
            f"{source.name}: value columns {clash} collide with match columns; rename the array"
        )
    valid_rows = np.flatnonzero(~np.isnat(raw_times))
    order = valid_rows[np.argsort(raw_times[valid_rows], kind="stable")]
    src_times, values = raw_times[order], values[order]
    finite = np.all(np.isfinite(values), axis=1)

    finite_rows = np.flatnonzero(finite)
    starts = stops = None
    if method == "nearest":
        tolerance_ns = _duration_ns(tolerance)
        any_index = _nearest_index(src_times, ref_times, tolerance_ns)
        finite_index = _nearest_index(src_times[finite_rows], ref_times, tolerance_ns)
    else:
        all_starts, all_stops = _sample_intervals(source, data, raw_times)
        starts, stops = all_starts[order], all_stops[order]
        any_index = _containing_index(starts, stops, ref_times)
        finite_index = _containing_index(starts[finite_rows], stops[finite_rows], ref_times)
    chosen = np.full(ref_times.size, -1, dtype=np.int64)
    hit = finite_index >= 0
    chosen[hit] = finite_rows[finite_index[hit]]

    reasons = np.full(ref_times.size, "no_sample", dtype=object)
    reasons[chosen >= 0] = "matched"
    reasons[(chosen < 0) & (any_index >= 0)] = "missing_value"
    if source.availability is not None:
        absent = source.availability.reasons_at(ref_times)
        replace = (any_index < 0) & (absent != "")
        reasons[replace] = absent[replace]

    sample = np.where(chosen >= 0, chosen, any_index)
    has_sample = sample >= 0
    picked = sample[has_sample]
    source_time = np.full(ref_times.size, _NAT)
    source_time[has_sample] = src_times[picked]
    dt_seconds = np.full(ref_times.size, np.nan)
    dt_seconds[has_sample] = (source_time[has_sample] - ref_times[has_sample]).astype("int64") / 1e9
    source_index = np.full(ref_times.size, -1, dtype=np.int64)
    source_index[has_sample] = order[picked]
    columns: dict[str, np.ndarray] = {
        "reference_time": ref_times,
        "source_time": source_time,
        "dt_seconds": dt_seconds,
        "source_index": source_index,
    }
    if starts is not None and stops is not None:
        source_start = np.full(ref_times.size, _NAT)
        source_stop = np.full(ref_times.size, _NAT)
        source_start[has_sample] = starts[picked]
        source_stop[has_sample] = stops[picked]
        columns["source_start"] = source_start
        columns["source_stop"] = source_stop
    for index, name in enumerate(value_columns):
        column = np.full(ref_times.size, np.nan)
        column[has_sample] = values[picked, index]
        columns[name] = column

    position_parameters: dict[str, Any] = {}
    if reference_position is not None and source_position is not None:
        from sopran.core.errors import FrameTransformError

        # Both observers are evaluated at the same instant: the source sample's time,
        # or the reference time where no sample was found. Their separation at one
        # instant does not depend on which frame (with a common origin) is used.
        position_time = np.where(has_sample, source_time, ref_times)
        target = frame or reference_position.frame
        ref_in_frame = reference_position.to_frame(target, context=context, times=position_time)
        src_in_frame = source_position.to_frame(target, context=context, times=position_time)
        if ref_in_frame.origin != src_in_frame.origin or ref_in_frame.frame != src_in_frame.frame:
            raise FrameTransformError(
                f"Positions of {reference_position.name} ({ref_in_frame.frame}, origin "
                f"{ref_in_frame.origin}) and {source_position.name} ({src_in_frame.frame}, "
                f"origin {src_in_frame.origin}) do not share axes and origin"
            )
        ref_xyz = ref_in_frame.at(position_time, max_gap=position_max_gap)
        src_xyz = src_in_frame.at(position_time, max_gap=position_max_gap)
        distance = np.linalg.norm(src_xyz - ref_xyz, axis=1)
        columns["position_time"] = position_time
        for axis, name in enumerate("xyz"):
            columns[f"reference_{name}_km"] = ref_xyz[:, axis]
        for axis, name in enumerate("xyz"):
            columns[f"source_{name}_km"] = src_xyz[:, axis]
        columns["distance_km"] = distance
        matched = reasons == "matched"
        reasons[matched & ~np.isfinite(distance)] = "no_position"
        if max_distance_km is not None:
            far = (reasons == "matched") & (distance > max_distance_km)
            reasons[far] = "beyond_distance"
        position_parameters = {
            "frame": ref_in_frame.frame,
            "origin": ref_in_frame.origin,
            "position_time": "source_time where a sample was found, else reference_time",
            "reference_position": reference_position.metadata(),
            "source_position": source_position.metadata(),
            "position_max_gap": None if position_max_gap is None else str(position_max_gap),
            "max_distance_km": max_distance_km,
            "frame_context": None if context is None else context.metadata(),
        }
    columns["reason"] = reasons.astype(str)

    units = {name: source.schema.units for name in value_columns}
    if position_parameters:
        units.update({name: "km" for name in columns if name.endswith("_km")})
    units["dt_seconds"] = "s"
    parameters: dict[str, Any] = {
        "method": method,
        "tolerance_seconds": None if tolerance is None else _duration_ns(tolerance) / 1e9,
        "interval": (
            None
            if method == "nearest"
            else "integration interval from the integration_time coordinate or the schema"
        ),
        "time_scale": "utc",
        "source": {
            "name": source.name,
            "units": source.schema.units,
            "frame": source.schema.frame or data.attrs.get("frame"),
            "time_scale": source.schema.time_scale or data.attrs.get("time_scale"),
            "time_reference": source.schema.time_reference or data.attrs.get("time_reference"),
            "integration_seconds": source.schema.integration_seconds,
            "availability": (
                None if source.availability is None else source.availability.to_metadata()
            ),
        },
        "reference": _reference_metadata(reference),
        "units": units,
        "source_files": [
            *(str(path) for path in getattr(reference, "files", ())),
            *(str(path) for path in source.files),
        ],
        **position_parameters,
    }
    return MatchResult(columns, value_columns, parameters)


_RESERVED_COLUMNS = frozenset(
    {
        "reference_time",
        "source_time",
        "dt_seconds",
        "source_index",
        "source_start",
        "source_stop",
        "position_time",
        "distance_km",
        "reason",
        *(f"{role}_{axis}_km" for role in ("reference", "source") for axis in "xyz"),
    }
)


def _require_utc(name: str, time_scale: object) -> None:
    if time_scale is None or str(time_scale).strip().lower() == "utc":
        return
    raise ValueError(
        f"{name}: times are in {time_scale}; match() compares UTC times only. "
        "Convert the times to UTC first."
    )


def _reference_times(reference: Any) -> np.ndarray:
    from sopran.core.alignment import TimeBins

    if isinstance(reference, TimeBins):
        stamps: Any = [
            np.datetime64(center.replace(tzinfo=None), "ns") for center in reference.centers
        ]
    elif hasattr(reference, "to_xarray"):
        stamps = reference.to_xarray().coords["time"].values
    else:
        stamps = reference
    values = np.asarray(stamps)
    if not np.issubdtype(values.dtype, np.datetime64):
        values = _parse_times(values)
    values = values.astype("datetime64[ns]").reshape(-1)
    if np.isnat(values).any():
        raise ValueError("Reference times contain NaT")
    return values


def _parse_times(values: np.ndarray) -> np.ndarray:
    from sopran.core.availability import _datetime64_ns

    return _datetime64_ns(values)


def _reference_metadata(reference: Any) -> dict[str, Any]:
    from sopran.core.alignment import TimeBins

    if isinstance(reference, TimeBins):
        return {"kind": "time_bins", "grid": reference.metadata()}
    if hasattr(reference, "to_xarray"):
        schema = getattr(reference, "schema", None)
        return {
            "kind": "observation",
            "name": getattr(reference, "name", None),
            "time_scale": getattr(schema, "time_scale", None),
            "time_reference": getattr(schema, "time_reference", None),
        }
    return {"kind": "times"}


def _value_matrix(name: str, data: Any) -> tuple[np.ndarray, tuple[str, ...]]:
    values = np.asarray(data.values, dtype=float)
    if values.ndim == 1:
        return values.reshape(-1, 1), (name,)
    if values.ndim == 2:
        dim = data.dims[1]
        labels = (
            [str(label) for label in data.coords[dim].values]
            if dim in data.coords
            else [str(index) for index in range(values.shape[1])]
        )
        return values, tuple(f"{name}_{label}" for label in labels)
    raise ValueError(f"{name}: match() supports (time,) or (time, component) arrays")


def _duration_ns(value: str | timedelta | None) -> int:
    from sopran.core.alignment import _parse_duration

    seconds = _parse_duration(value).total_seconds()
    if seconds < 0:
        raise ValueError("tolerance must not be negative")
    return int(round(seconds * 1e9))


def _nearest_index(times: np.ndarray, targets: np.ndarray, tolerance_ns: int) -> np.ndarray:
    """Index of the nearest time within the tolerance (earlier one on ties), else -1."""

    out = np.full(targets.size, -1, dtype=np.int64)
    if times.size == 0 or targets.size == 0:
        return out
    stamps = times.astype("int64")
    query = targets.astype("int64")
    right = np.searchsorted(stamps, query, side="left")
    left = np.clip(right - 1, 0, stamps.size - 1)
    right_clipped = np.clip(right, 0, stamps.size - 1)
    left_gap = np.where(right > 0, np.abs(query - stamps[left]), np.iinfo(np.int64).max)
    right_gap = np.where(
        right < stamps.size, np.abs(stamps[right_clipped] - query), np.iinfo(np.int64).max
    )
    use_left = left_gap <= right_gap
    best = np.where(use_left, left, right_clipped)
    gap = np.where(use_left, left_gap, right_gap)
    within = gap <= tolerance_ns
    out[within] = best[within]
    return out


def _sample_intervals(
    source: SopranArray, data: Any, times: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    schema = source.schema
    reference = schema.time_reference or data.attrs.get("time_reference")
    if INTEGRATION_COORD in data.coords:
        widths = np.asarray(data.coords[INTEGRATION_COORD].values, dtype=float).reshape(-1)
        if widths.shape != times.shape:
            raise ValueError(f"{source.name}: {INTEGRATION_COORD} must have one value per time")
    elif schema.integration_seconds is not None:
        widths = np.full(times.size, float(schema.integration_seconds))
    else:
        raise ValueError(
            f"{source.name}: method='containing' needs integration_seconds in the schema "
            f"or an {INTEGRATION_COORD!r} coordinate"
        )
    if reference is None:
        raise ValueError(f"{source.name}: method='containing' needs the schema's time_reference")
    usable = np.isfinite(widths) & (widths > 0)
    widths = np.where(usable, widths, 0.0)  # samples without an interval contain nothing
    starts = np.empty(times.size, dtype="datetime64[ns]")
    stops = np.empty(times.size, dtype="datetime64[ns]")
    for unique_width in np.unique(widths):
        selected = widths == unique_width
        begin, end = time_reference_offsets(reference, float(unique_width))
        starts[selected] = times[selected] + np.timedelta64(int(round(begin * 1e9)), "ns")
        stops[selected] = times[selected] + np.timedelta64(int(round(end * 1e9)), "ns")
    return starts, stops


def _containing_index(starts: np.ndarray, stops: np.ndarray, targets: np.ndarray) -> np.ndarray:
    """Index of a sample whose ``[start, stop)`` holds each target, else -1.

    The sample that started last before the target is preferred; when it ended
    before the target, the sample reaching farthest among earlier ones is taken
    if it still contains the target (overlapping intervals).
    """

    out = np.full(targets.size, -1, dtype=np.int64)
    if starts.size == 0 or targets.size == 0:
        return out
    order = np.argsort(starts, kind="stable")
    begin = starts[order].astype("int64")
    end = stops[order].astype("int64")
    reach = np.maximum.accumulate(end)
    # Running argmax of the stops: the latest position whose stop equals the running max.
    reach_index = np.maximum.accumulate(np.where(end >= reach, np.arange(end.size), 0))
    query = targets.astype("int64")
    last = np.searchsorted(begin, query, side="right") - 1
    valid = last >= 0
    rows = np.flatnonzero(valid)
    latest = last[rows]
    direct = end[latest] > query[rows]
    out[rows[direct]] = order[latest[direct]]
    rest = rows[~direct]
    covered = reach[last[rest]] > query[rest]
    out[rest[covered]] = order[reach_index[last[rest[covered]]]]
    return out


__all__ = ["MATCH_REASONS", "MatchMethod", "MatchReason", "MatchResult", "match"]
