"""Versioned daily CDF files used by NASA SPDF mission readers."""

from __future__ import annotations

import re
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np

from sopran.core.archive import (
    ArchiveFiles,
    list_archive_files,
    newest_local_version,
    newest_version,
)
from sopran.core.config import DownloadMode
from sopran.core.errors import DatasetNotFoundError
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    import xarray as xr


def daily_cdf_paths(
    files: ArchiveFiles,
    directory: str,
    dataset: str,
    time: TimeRange,
    download: DownloadMode,
    missing: Literal["empty", "warn", "error"],
) -> list[Path]:
    if missing not in {"empty", "warn", "error"}:
        raise ValueError("missing must be 'empty', 'warn', or 'error'")
    paths: list[Path] = []
    listings: dict[str, tuple[str, ...]] = {}
    absent: list[str] = []
    for day in time.days():
        folder = f"{directory}/{day[:4]}"
        stem = f"{dataset}_{day.replace('-', '')}"
        pattern = re.compile(rf"{re.escape(stem)}_v(\d+)\.cdf")
        name = None
        if download != "always":
            name = newest_local_version(files.locations(folder), pattern)
        if name is None and download != "never":
            if folder not in listings:
                listings[folder] = list_archive_files(f"{files.base_url}{folder}/")
            name = newest_version(listings[folder], pattern)
        path = None if name is None else files.fetch(f"{folder}/{name}", download=download)
        if path is None:
            absent.append(day)
        else:
            paths.append(path)
    if absent and missing != "empty":
        message = f"{dataset.upper()} has no file for {len(absent)} days: {', '.join(absent[:5])}"
        if missing == "error":
            raise DatasetNotFoundError(message)
        warnings.warn(message, UserWarning, stacklevel=3)
    return paths


def select_cdf_interval(arrays: Sequence[xr.DataArray], time: TimeRange) -> xr.DataArray:
    import xarray as xr

    data = xr.concat(arrays, dim="time").sortby("time")
    start = np.datetime64(time.start.replace(tzinfo=None), "ns")
    stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
    times = data.time.values
    return data.isel(time=np.flatnonzero((times >= start) & (times < stop)))
