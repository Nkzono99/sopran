"""Store caches of KAGUYA products: input identities, coverage checks and source paths.

A cached product is keyed by the settings that change it and by the content of its
input files (name and SHA-256), never by where those files are, so the same inputs
give the same Store entry on every machine and a replaced input gives a new one.
A cache entry answers a request only when its complete shards cover the whole
requested interval.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal, cast

from sopran.core.errors import DatasetNotFoundError
from sopran.core.store import (
    DatasetRecord,
    Store,
    file_content_reference,
)
from sopran.core.time import TimeRange, _filter_polars_time, period
from sopran.missions.kaguya.archive import FoundFile, Retrieval

CacheMode = Literal["use", "refresh", "never"]


def validate_cache_mode(cache: object) -> CacheMode:
    if cache not in ("use", "refresh", "never"):
        raise ValueError("cache must be 'use', 'refresh', or 'never'")
    return cast(CacheMode, cache)


def input_identities(paths: Iterable[Path]) -> list[dict[str, str]]:
    """Name and SHA-256 of each input, cached by path, size and modification time."""

    identities = {_identity(Path(path)) for path in paths}
    return [{"name": name, "sha256": checksum} for name, checksum in sorted(identities)]


def input_digest(paths: Iterable[Path]) -> str:
    """Short hash of :func:`input_identities`, for variant IDs."""

    encoded = json.dumps(input_identities(paths), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def _identity(path: Path) -> tuple[str, str]:
    reference = file_content_reference(path)
    return path.name, str(reference["checksum"])


def cached_record(
    store: Store,
    dataset_id: str,
    *,
    layer: str,
    variant_id: str,
    time: TimeRange,
    variant: Mapping[str, Any] | None = None,
) -> DatasetRecord | None:
    """The cache entry that covers ``time`` with matching ``variant``, else ``None``."""

    try:
        record = store.dataset(dataset_id, layer=layer, variant_id=variant_id)
    except DatasetNotFoundError:
        return None
    if variant is not None and not record_variant_matches(record, variant):
        return None
    if not shards_cover(record, time):
        return None
    return record


def retrieval_cache(
    store: Store,
    dataset_id: str,
    *,
    layer: str,
    variant_id: str,
    time: TimeRange,
    retrieval: Retrieval,
) -> tuple[DatasetRecord | None, Retrieval]:
    """Reuse an unambiguous, covered cache when raw inputs are offline."""
    exact = cached_record(store, dataset_id, layer=layer, variant_id=variant_id, time=time)
    if exact is not None or not any(unit.reason == "not_downloaded" for unit in retrieval.missing):
        return exact, retrieval
    variants = store.dataset_path(dataset_id, layer=layer) / "variants"
    prefix, _, _ = variant_id.rpartition("_in")
    matches = []
    current = input_identities(retrieval.files)
    for manifest in variants.glob(f"{prefix}_in*/dataset.json"):
        candidate = DatasetRecord(manifest.parent)
        if not shards_cover(candidate, time):
            continue
        settings = candidate.manifest().get("variant") or {}
        inputs = settings.get("lmag_files", settings.get("lrs_files", ()))
        if not all(item in inputs for item in current):
            continue
        paths = dataset_source_paths(store, candidate)
        found = list(retrieval.found)
        for gap in retrieval.missing:
            if gap.reason != "not_downloaded":
                continue
            path = next((p for p in paths if p.name in (gap.provider_path or "")), None)
            if path is None or gap.time is None:
                break
            found.append(FoundFile(path.name, path, gap.time))
        else:
            gaps = tuple(unit for unit in retrieval.missing if unit.reason != "not_downloaded")
            matches.append((candidate, Retrieval(time, tuple(found), gaps)))
    return matches[0] if len(matches) == 1 else (None, retrieval)


def record_variant_matches(record: DatasetRecord, variant: Mapping[str, Any]) -> bool:
    stored = record.manifest().get("variant") or {}
    return all(stored.get(name) == value for name, value in variant.items())


def shards_cover(record: DatasetRecord, time: TimeRange, *, include_failed: bool = False) -> bool:
    """Whether the complete shards of ``record`` together cover ``time``.

    The manifest's ``time_coverage`` spans every appended shard, including gaps
    between them, so it cannot tell whether an interval was computed.
    """

    intervals: list[TimeRange] = []
    statuses = ("complete", "failed") if include_failed else ("complete",)
    for shard in record.shards():
        if shard.get("status") not in statuses:
            continue
        interval = _interval(shard.get("start"), shard.get("stop"))
        if interval is not None:
            intervals.append(interval)
    reached = time.start
    for interval in sorted(intervals, key=lambda item: item.start):
        if interval.start > reached:
            break
        reached = max(reached, interval.stop)
        if reached >= time.stop:
            return True
    return False


def shards_within(record: DatasetRecord, time: TimeRange) -> bool:
    """Whether every shard of ``record`` lies inside ``time`` (a rewrite replaces them all)."""

    for shard in record.shards():
        interval = _interval(shard.get("start"), shard.get("stop"))
        if interval is None or interval.start < time.start or interval.stop > time.stop:
            return False
    return True


def read_cached_frame(record: DatasetRecord, dataset_id: str, time: TimeRange) -> Any:
    return _filter_polars_time(record.scan(dataset_id=dataset_id).collect(), time)


def dataset_source_paths(
    store: Store,
    record: DatasetRecord,
    *,
    provider_paths: Iterable[str] | None = None,
) -> tuple[Path, ...]:
    """Local paths of a cached dataset's Store sources, as an uncached load lists them.

    Manifest ``source_files`` are Store-root relative. ``provider_paths`` keeps only
    the files of the requested period (a cache may record auxiliary inputs such as
    SPICE kernels). Sources outside the Store are recorded by content only and have
    no path to restore.
    """

    names = None if provider_paths is None else {Path(item).name for item in provider_paths}
    paths: list[Path] = []
    for source in record.manifest().get("source_files") or ():
        path = Path(str(source))
        if not path.is_absolute():
            path = Path(store.root or ".") / path
        if names is None or path.name in names:
            paths.append(path)
    return tuple(paths)


def _interval(start: object, stop: object) -> TimeRange | None:
    if not start or not stop:
        return None
    try:
        return period(str(start), str(stop))
    except (TypeError, ValueError):
        return None


__all__ = [
    "CacheMode",
    "cached_record",
    "dataset_source_paths",
    "input_digest",
    "input_identities",
    "read_cached_frame",
    "record_variant_matches",
    "shards_cover",
    "shards_within",
    "validate_cache_mode",
]
