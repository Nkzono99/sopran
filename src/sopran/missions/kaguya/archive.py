"""Where KAGUYA files come from, where they live in the Store, and why some are absent.

PDS3 products (PACE PBF, LMAG, LRS) and the SELENE SPICE kernels come from JAXA
DARTS and live at ``raw/kaguya/darts-pds3/<path>``, where ``<path>`` is the path below
``https://data.darts.isas.jaxa.jp/pub/pds3/``. The PACE FOV and INFO calibration
tables come from the Kyoto University distribution point used by the SPEDAS KAGUYA
plugin and live at ``raw/kaguya/kyoto-u-kaguya-pace-calibration/<path>``.

External PDS mirrors (``Kaguya(data_root=..., fallback_roots=...)``) keep the
provider's directory layout; they are read before anything is retrieved and are
never written to. Files of earlier versions under ``raw/kaguya/pds3/``,
``raw/kaguya/calibration/pace/`` and ``raw/spice/kernels/selene/`` move to the
layout above with ``sopran-store migrate-raw``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from sopran.core.archive import ArchiveFiles, FileResult
from sopran.core.availability import Availability, MissingReason, MissingUnit
from sopran.core.config import DownloadMode
from sopran.core.plan import PlannedFile
from sopran.core.raw_layout import (
    RawLayoutRule,
    RawLocation,
    prefix_rule,
    register_raw_layout_rule,
)
from sopran.core.store import Store
from sopran.core.time import TimeRange
from sopran.missions.kaguya.pace import PACE_CALIBRATION_BASE_URL

DARTS_PDS3_BASE_URL = "https://data.darts.isas.jaxa.jp/pub/pds3/"
DARTS_PDS3_PROVIDER = "darts-pds3"
PACE_CALIBRATION_PROVIDER = "kyoto-u-kaguya-pace-calibration"
#: SELENE SPICE kernels inside the DARTS PDS3 archive.
SELENE_SPICE_PREFIX = "sln-l-spice-6-v1.0/slnsp_1000/data/"
#: From launch (2007-09-14) through the controlled impact (2009-06-10 UTC). Days
#: outside have no KAGUYA products, so loads report them as ``outside_coverage``
#: without looking for files.
KAGUYA_MISSION_PERIOD = TimeRange(
    datetime(2007, 9, 14, tzinfo=UTC), datetime(2009, 6, 11, tzinfo=UTC)
)
# Missing reasons that a later retrieval cannot change; a result whose only gaps
# have these reasons may be cached.
_FINAL_REASONS = frozenset({"outside_coverage", "no_records"})


def kaguya_data_version(provider_path: str) -> str | None:
    """Product version from a DARTS volume name, such as ``v3.0`` for ``...-v3.0/...``."""

    for part in PurePosixPath(provider_path).parts:
        if "-v" in part:
            version = part.rsplit("-v", 1)[-1]
            if version:
                return f"v{version}"
    return None


@dataclass(frozen=True)
class KaguyaArchive:
    """DARTS PDS3 files and PACE calibration tables of one Store, with read-only mirrors.

    ``mirrors`` are PDS3 roots in provider layout (``data_root`` first, then
    ``fallback_roots``); ``calibration_mirrors`` hold the calibration tables below
    ``public/``.
    """

    store: Store
    mirrors: tuple[Path, ...] = ()
    calibration_mirrors: tuple[Path, ...] = ()

    @classmethod
    def create(
        cls,
        store: Store,
        *,
        data_root: Path | str | None = None,
        fallback_roots: Iterable[Path | str] = (),
    ) -> KaguyaArchive:
        roots = tuple(Path(root) for root in fallback_roots)
        mirrors = ((Path(data_root),) if data_root is not None else ()) + roots
        # A legacy mirror named ``public`` holds the calibration tables of ``public/...``.
        calibration = tuple(
            root.parent if root.name.casefold() == "public" else root for root in roots
        )
        return cls(store, mirrors, calibration)

    @property
    def pds3(self) -> ArchiveFiles:
        return ArchiveFiles(self.store, "kaguya", DARTS_PDS3_PROVIDER, DARTS_PDS3_BASE_URL)

    @property
    def calibration(self) -> ArchiveFiles:
        return ArchiveFiles(
            self.store, "kaguya", PACE_CALIBRATION_PROVIDER, PACE_CALIBRATION_BASE_URL
        )

    def files(self, *, calibration: bool = False) -> ArchiveFiles:
        return self.calibration if calibration else self.pds3

    def mirror_path(self, provider_path: str, *, calibration: bool = False) -> Path | None:
        """The file in an external mirror, or ``None``."""

        roots = self.calibration_mirrors if calibration else self.mirrors
        for root in roots:
            candidate = root / provider_path
            if candidate.is_file():
                return candidate
        return None

    def planned(
        self,
        provider_path: str,
        *,
        time: TimeRange | None = None,
        role: str = "data",
        calibration: bool = False,
        note: str | None = None,
    ) -> PlannedFile:
        """Plan entry of one file; local filesystem checks only."""

        files = self.files(calibration=calibration)
        planned = files.planned(provider_path, time=time, role=role, note=note)
        if planned.status in ("local", "shared"):
            return planned
        if self.mirror_path(provider_path, calibration=calibration) is not None:
            return replace(planned, status="local", raw_path=None, note="external mirror")
        return planned

    def is_local(self, provider_path: str, *, calibration: bool = False) -> bool:
        """Whether the file is in the Store or a mirror (the shared raw directory is not read)."""

        return (
            self.files(calibration=calibration).path(provider_path).is_file()
            or self.mirror_path(provider_path, calibration=calibration) is not None
        )

    def local(self, provider_path: str, *, calibration: bool = False) -> Path | None:
        """The file in the Store, a mirror or the shared raw directory (copied), else ``None``."""

        files = self.files(calibration=calibration)
        if files.path(provider_path).is_file():
            return files.path(provider_path)
        mirror = self.mirror_path(provider_path, calibration=calibration)
        if mirror is not None:
            return mirror
        return files.resolve(provider_path, download="never").path

    def resolve(
        self, provider_path: str, *, download: DownloadMode, calibration: bool = False
    ) -> FileResult:
        """Local file per ``download``, retrieving it into the Store when allowed.

        ``never`` and ``missing`` read the Store, the mirrors and the shared raw
        directory first; ``always`` retrieves again into the Store.
        """

        files = self.files(calibration=calibration)
        if download != "always":
            path = self.local(provider_path, calibration=calibration)
            if path is not None:
                return FileResult(provider_path, path, url=files.url(provider_path))
        return files.resolve(
            provider_path,
            download=download,
            data_version=None if calibration else kaguya_data_version(provider_path),
        )


@dataclass(frozen=True)
class RetrievalUnit:
    """One retrieval unit of a request: the window it covers and its candidate files.

    The first candidate that exists is read (LMAG days have a nominal and an
    optional file; other products have one).
    """

    window: TimeRange
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class FoundFile:
    provider_path: str
    path: Path
    window: TimeRange


@dataclass(frozen=True)
class Retrieval:
    """Files obtained for a request and the units that have none, with reasons."""

    requested: TimeRange
    found: tuple[FoundFile, ...] = ()
    missing: tuple[MissingUnit, ...] = ()

    @property
    def files(self) -> tuple[Path, ...]:
        seen: dict[Path, None] = {}
        for item in self.found:
            seen.setdefault(item.path, None)
        return tuple(seen)

    def availability(self, record_times: Any | None = None) -> Availability:
        """Missing units; with ``record_times``, also files without records in their window."""

        units = list(self.missing)
        if record_times is not None:
            times = np.asarray(record_times, dtype="datetime64[ns]").reshape(-1)
            checked: set[TimeRange] = set()
            for item in self.found:
                if item.window in checked:
                    continue
                checked.add(item.window)
                start = _datetime64(item.window.start)
                stop = _datetime64(item.window.stop)
                if not np.any((times >= start) & (times < stop)):
                    units.append(MissingUnit(item.window, "no_records", item.provider_path))
        return Availability(self.requested, tuple(units))

    def merge(self, other: Retrieval) -> Retrieval:
        return Retrieval(self.requested, self.found + other.found, self.missing + other.missing)


def availability_is_final(availability: Availability) -> bool:
    """Whether every gap is permanent, so the result may be cached as complete."""

    return all(unit.reason in _FINAL_REASONS for unit in availability.missing)


def in_mission(window: TimeRange) -> bool:
    return window.start < KAGUYA_MISSION_PERIOD.stop and window.stop > KAGUYA_MISSION_PERIOD.start


def retrieve(
    archive: KaguyaArchive,
    requested: TimeRange,
    units: Sequence[RetrievalUnit],
    *,
    download: DownloadMode,
) -> Retrieval:
    """Obtain the files of ``units`` per ``download``; record why the others are absent."""

    found: list[FoundFile] = []
    missing: list[MissingUnit] = []
    for unit in units:
        if not in_mission(unit.window):
            missing.append(MissingUnit(unit.window, "outside_coverage", unit.candidates[0]))
            continue
        hit = _local_candidate(archive, unit) if download != "always" else None
        reasons: list[MissingReason] = []
        if hit is None and download != "never":
            for candidate in unit.candidates:
                result = archive.resolve(candidate, download=download)
                if result.path is not None:
                    hit = (candidate, result.path)
                    break
                if result.reason is not None:
                    reasons.append(result.reason)
        if hit is None:
            reason: MissingReason = (
                "not_in_archive" if reasons and all(r == "not_in_archive" for r in reasons)
                else "not_downloaded"
            )
            missing.append(MissingUnit(unit.window, reason, _shown(unit.candidates)))
            continue
        found.append(FoundFile(hit[0], hit[1], unit.window))
    return Retrieval(requested, tuple(found), tuple(missing))


def plan_units(
    archive: KaguyaArchive, units: Sequence[RetrievalUnit], *, role: str = "data"
) -> tuple[PlannedFile, ...]:
    """Plan entries of ``units`` (local checks only)."""

    planned: list[PlannedFile] = []
    for unit in units:
        if not in_mission(unit.window):
            planned.append(
                PlannedFile(
                    provider_path=unit.candidates[0],
                    status="unavailable",
                    raw_path=archive.pds3.raw_relative(unit.candidates[0]),
                    time=unit.window,
                    role=role,
                    note="outside the KAGUYA mission period (2007-09-14..2009-06-10)",
                )
            )
            continue
        entries = [
            archive.planned(candidate, time=unit.window, role=role)
            for candidate in unit.candidates
        ]
        local = [entry for entry in entries if entry.status in ("local", "shared")]
        if local:
            planned.append(local[0])
            continue
        planned.append(entries[0])
        planned.extend(
            replace(entry, note=f"read when {unit.candidates[0]} is not in the archive")
            for entry in entries[1:]
        )
    return tuple(planned)


def _local_candidate(archive: KaguyaArchive, unit: RetrievalUnit) -> tuple[str, Path] | None:
    for candidate in unit.candidates:
        path = archive.local(candidate)
        if path is not None:
            return candidate, path
    return None


def _shown(candidates: tuple[str, ...]) -> str:
    return candidates[0] if len(candidates) == 1 else " | ".join(candidates)


def _datetime64(value: datetime) -> np.datetime64:
    return np.datetime64(value.astimezone(UTC).replace(tzinfo=None), "ns")


# Raw layout of earlier versions.


def _with_data_version(rule: RawLayoutRule) -> RawLayoutRule:
    def versioned(
        path: PurePosixPath, manifest: Mapping[str, Any] | None
    ) -> RawLocation | None:
        location = rule(path, manifest)
        if location is None or location.data_version is not None:
            return location
        return replace(location, data_version=kaguya_data_version(location.provider_path))

    return versioned


LEGACY_RAW_LAYOUT_RULES: tuple[tuple[str, RawLayoutRule], ...] = (
    (
        "kaguya",
        _with_data_version(
            prefix_rule(
                "kaguya/pds3",
                mission="kaguya",
                provider=DARTS_PDS3_PROVIDER,
                base_url=DARTS_PDS3_BASE_URL,
            )
        ),
    ),
    (
        "kaguya",
        prefix_rule(
            "kaguya/calibration/pace",
            mission="kaguya",
            provider=PACE_CALIBRATION_PROVIDER,
            base_url=PACE_CALIBRATION_BASE_URL,
        ),
    ),
    (
        "spice",
        _with_data_version(
            prefix_rule(
                "spice/kernels/selene",
                mission="kaguya",
                provider=DARTS_PDS3_PROVIDER,
                provider_prefix=SELENE_SPICE_PREFIX,
                base_url=DARTS_PDS3_BASE_URL,
            )
        ),
    ),
)

for _directory, _rule in LEGACY_RAW_LAYOUT_RULES:
    register_raw_layout_rule(_directory, _rule)


__all__ = [
    "DARTS_PDS3_BASE_URL",
    "DARTS_PDS3_PROVIDER",
    "KAGUYA_MISSION_PERIOD",
    "PACE_CALIBRATION_PROVIDER",
    "SELENE_SPICE_PREFIX",
    "FoundFile",
    "KaguyaArchive",
    "Retrieval",
    "RetrievalUnit",
    "availability_is_final",
    "in_mission",
    "kaguya_data_version",
    "plan_units",
    "retrieve",
]
