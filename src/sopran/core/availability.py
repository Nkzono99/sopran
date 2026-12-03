"""Why part of a requested interval has no data.

A load that returns fewer records than the interval could hold records the reason
for every missing retrieval unit (a daily file, a monthly file, a product): it was
not downloaded, the provider has no file for it, it lies outside the product's
coverage, it has no records, or it needs manual acquisition. Values that were
measured but flagged or filled stay in the data as NaN; these reasons describe
data that is absent altogether.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

import numpy as np

from sopran.core.errors import DatasetNotFoundError
from sopran.core.time import TimeRange

MissingReason = Literal[
    "not_downloaded",
    "not_in_archive",
    "outside_coverage",
    "no_records",
    "manual_acquisition",
]
MISSING_REASONS: tuple[MissingReason, ...] = (
    "not_downloaded",
    "not_in_archive",
    "outside_coverage",
    "no_records",
    "manual_acquisition",
)
MissingMode = Literal["empty", "warn", "error"]
MISSING_MODES: tuple[MissingMode, ...] = ("empty", "warn", "error")

_REASON_TEXT: dict[str, str] = {
    "not_downloaded": "not in the Store and download='never'",
    "not_in_archive": "the provider has no file",
    "outside_coverage": "outside the product's coverage",
    "no_records": "the file has no records in the interval",
    "manual_acquisition": "requires manual acquisition",
}


def validate_missing_mode(value: object) -> MissingMode:
    """Return ``value`` as a missing mode or raise ``ValueError``."""

    if value not in MISSING_MODES:
        raise ValueError("missing must be 'empty', 'warn', or 'error'")
    return cast(MissingMode, value)


@dataclass(frozen=True)
class MissingUnit:
    """One retrieval unit without data and the reason."""

    time: TimeRange | None
    reason: MissingReason
    provider_path: str | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.reason not in MISSING_REASONS:
            raise ValueError(
                f"missing reason must be one of {', '.join(MISSING_REASONS)}; got {self.reason!r}"
            )

    def to_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "reason": self.reason,
            "time": (
                None
                if self.time is None
                else {"start": self.time.start_iso, "stop": self.time.stop_iso}
            ),
            "provider_path": self.provider_path,
        }
        if self.detail is not None:
            metadata["detail"] = self.detail
        return metadata

    def label(self) -> str:
        span = f"{self.time.start_iso}..{self.time.stop_iso}" if self.time else ""
        where = " ".join(filter(None, (self.provider_path, span))) or "product"
        return f"{where} ({_REASON_TEXT[self.reason]})"


@dataclass(frozen=True)
class Availability:
    """Retrieval units of a load that have no data, with reasons."""

    requested: TimeRange | None
    missing: tuple[MissingUnit, ...] = ()

    @classmethod
    def from_units(cls, requested: TimeRange | None, units: Iterable[MissingUnit]) -> Availability:
        return cls(requested, tuple(units))

    @property
    def complete(self) -> bool:
        return not self.missing

    def reason_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for unit in self.missing:
            counts[unit.reason] = counts.get(unit.reason, 0) + 1
        return counts

    def merge(self, *others: Availability) -> Availability:
        """Combine availability of loads over the same request (e.g. several inputs)."""

        units = list(self.missing)
        for other in others:
            if other.requested != self.requested:
                raise ValueError(
                    "Availability.merge() needs the same requested interval; got "
                    f"{self.requested} and {other.requested}"
                )
            units.extend(unit for unit in other.missing if unit not in units)
        return Availability(self.requested, tuple(units))

    def reasons_at(self, times: Sequence[object] | np.ndarray) -> np.ndarray:
        """Missing reason covering each time, or ``""`` where no unit is missing.

        Units without a time (a whole product) cover the requested interval, or
        every time when the request had no interval.
        """

        values = _datetime64_ns(times)
        out = np.full(values.shape, "", dtype=object)
        for unit in self.missing:
            span = unit.time if unit.time is not None else self.requested
            if span is None:
                out[out == ""] = unit.reason
                continue
            start = np.datetime64(span.start.replace(tzinfo=None), "ns")
            stop = np.datetime64(span.stop.replace(tzinfo=None), "ns")
            inside = (values >= start) & (values < stop) & (out == "")
            out[inside] = unit.reason
        return out

    def to_metadata(self) -> dict[str, Any]:
        return {
            "requested": (
                None
                if self.requested is None
                else {"start": self.requested.start_iso, "stop": self.requested.stop_iso}
            ),
            "complete": self.complete,
            "reasons": self.reason_counts(),
            "missing": [unit.to_metadata() for unit in self.missing],
        }

    def summary(self) -> str:
        if self.complete:
            return "complete"
        counts = ", ".join(f"{reason} {count}" for reason, count in self.reason_counts().items())
        return f"{len(self.missing)} missing ({counts})"

    def report(self, missing: MissingMode, *, label: str, stacklevel: int = 3) -> None:
        """Warn or raise per ``missing`` when units are missing; ``empty`` stays silent."""

        validate_missing_mode(missing)
        if self.complete or missing == "empty":
            return
        shown = "; ".join(unit.label() for unit in self.missing[:5])
        more = len(self.missing) - 5
        suffix = f"; and {more} more" if more > 0 else ""
        message = f"{label} has no data for {len(self.missing)} units: {shown}{suffix}"
        if any(unit.reason == "not_downloaded" for unit in self.missing):
            message += ". Pass download='missing' to retrieve them."
        if missing == "error":
            raise DatasetNotFoundError(message)
        warnings.warn(message, UserWarning, stacklevel=stacklevel)


def _datetime64_ns(times: Sequence[object] | np.ndarray) -> np.ndarray:
    array = np.asarray(times)
    if np.issubdtype(array.dtype, np.datetime64):
        return array.astype("datetime64[ns]")
    converted = [
        np.datetime64(item.astimezone(UTC).replace(tzinfo=None), "ns")
        if isinstance(item, datetime) and item.tzinfo is not None
        else np.datetime64(item, "ns")
        for item in array.reshape(-1).tolist()
    ]
    return np.asarray(converted, dtype="datetime64[ns]").reshape(array.shape)


__all__ = [
    "MISSING_MODES",
    "MISSING_REASONS",
    "Availability",
    "MissingMode",
    "MissingReason",
    "MissingUnit",
    "validate_missing_mode",
]
