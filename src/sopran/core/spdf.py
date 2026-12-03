"""Versioned daily CDF files used by NASA SPDF mission readers."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from sopran.core.archive import ArchiveFiles, versioned_name_pattern
from sopran.core.availability import MissingUnit
from sopran.core.config import DownloadMode
from sopran.core.plan import PlannedFile
from sopran.core.time import TimeRange, day

if TYPE_CHECKING:
    import xarray as xr


def daily_cdf_relative(directory: str, dataset: str, label: str) -> tuple[str, str, str]:
    """Year folder, file stem and display pattern of one day's versioned CDF."""

    folder = f"{directory}/{label[:4]}"
    stem = f"{dataset}_{label.replace('-', '')}"
    return folder, stem, f"{stem}_v*.cdf"


def daily_cdf_plan(
    files: ArchiveFiles, directory: str, dataset: str, time: TimeRange
) -> tuple[PlannedFile, ...]:
    """Plan entries of the daily CDFs touching ``time`` (local checks only)."""

    planned = []
    for label in time.days():
        folder, stem, display = daily_cdf_relative(directory, dataset, label)
        planned.append(
            files.planned_versioned(
                folder, versioned_name_pattern(stem, ".cdf"), display, time=day(label)
            )
        )
    return tuple(planned)


def daily_cdf_paths(
    files: ArchiveFiles,
    directory: str,
    dataset: str,
    time: TimeRange,
    download: DownloadMode,
) -> tuple[list[Path], tuple[MissingUnit, ...]]:
    """Newest daily CDF per day of ``time`` and the days without one, with reasons."""

    paths: list[Path] = []
    missing: list[MissingUnit] = []
    listings: dict[str, tuple[str, ...]] = {}
    for label in time.days():
        folder, stem, display = daily_cdf_relative(directory, dataset, label)
        result = files.resolve_versioned(
            folder,
            versioned_name_pattern(stem, ".cdf"),
            download=download,
            listings=listings,
            display=display,
        )
        if result.path is not None:
            paths.append(result.path)
        else:
            unit = result.missing_unit(day(label))
            if unit is not None:
                missing.append(unit)
    return paths, tuple(missing)


def select_cdf_interval(arrays: Sequence[xr.DataArray], time: TimeRange) -> xr.DataArray:
    """Concatenate daily arrays, keep ``[start, stop)`` and drop repeated records.

    Adjacent daily files can both hold a record at their shared boundary. Of
    records with the same time, the first one whose values are all finite is kept
    (the first one when none is).
    """

    import xarray as xr

    data = xr.concat(arrays, dim="time").sortby("time")
    start = np.datetime64(time.start.replace(tzinfo=None), "ns")
    stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
    times = data.time.values
    inside = np.flatnonzero((times >= start) & (times < stop))
    if inside.size < 2:
        return data.isel(time=inside)
    values = np.asarray(data.values[inside], dtype=float).reshape(inside.size, -1)
    finite = np.all(np.isfinite(values), axis=1)
    order = np.lexsort((~finite, times[inside]))  # by time, finite records first
    ranked = inside[order]
    first = np.ones(ranked.size, dtype=bool)
    first[1:] = times[ranked[1:]] != times[ranked[:-1]]
    return data.isel(time=np.sort(ranked[first]))


def day_ranges(time: TimeRange) -> tuple[TimeRange, ...]:
    """UTC day ranges touched by ``time``."""

    return tuple(day(label) for label in time.days())


__all__ = [
    "daily_cdf_paths",
    "daily_cdf_plan",
    "daily_cdf_relative",
    "day_ranges",
    "select_cdf_interval",
]
