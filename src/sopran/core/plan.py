"""The plan every data endpoint returns before it reads anything.

``endpoint.plan(time)`` lists the files a ``load()`` with the same arguments would
read, where each one is now (in the local Store, only in the shared raw directory,
only at the provider, unavailable, or awaiting manual acquisition) and the
parameters that select the product. Planning checks the local filesystem only; it
never lists or downloads remote archives.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any, Literal

from sopran.core.time import TimeRange

PlannedFileStatus = Literal["local", "shared", "remote", "unavailable", "manual"]
PLANNED_FILE_STATUSES: tuple[PlannedFileStatus, ...] = (
    "local",
    "shared",
    "remote",
    "unavailable",
    "manual",
)


@dataclass(frozen=True)
class PlannedFile:
    """One input file of a plan.

    ``provider_path`` is the path inside the provider's archive. For versioned
    files whose newest name is only known from a directory listing it is a glob
    pattern such as ``.../ac_h0_mfi_20080101_v*.cdf``. ``raw_path`` is the
    Store-root-relative location (``raw/<mission>/<provider>/<provider_path>``).

    ``status`` is ``local`` (in the Store), ``shared`` (only in the shared raw
    directory; copied on load), ``remote`` (retrieved on load unless
    ``download="never"``), ``unavailable`` (outside the product's coverage) or
    ``manual`` (needs manual acquisition).
    """

    provider_path: str
    status: PlannedFileStatus
    url: str | None = None
    raw_path: str | None = None
    time: TimeRange | None = None
    role: str = "data"
    note: str | None = None

    def __post_init__(self) -> None:
        if self.status not in PLANNED_FILE_STATUSES:
            raise ValueError(
                f"PlannedFile status must be one of {', '.join(PLANNED_FILE_STATUSES)}; "
                f"got {self.status!r}"
            )

    def to_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "provider_path": self.provider_path,
            "status": self.status,
            "url": self.url,
            "raw_path": self.raw_path,
            "role": self.role,
        }
        if self.time is not None:
            metadata["time"] = {"start": self.time.start_iso, "stop": self.time.stop_iso}
        if self.note is not None:
            metadata["note"] = self.note
        return metadata


@dataclass(frozen=True)
class LoadPlan:
    """What ``load()`` with the same arguments reads, without reading it.

    ``parameters`` holds the arguments that select the product (mode, resolution,
    region, calibration options); ``remote_directories`` lists the archive
    directories whose listings choose versioned file names.
    """

    dataset_id: str
    time: TimeRange | None = None
    files: tuple[PlannedFile, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)
    download: str | None = None
    remote_directories: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def urls(self) -> tuple[str, ...]:
        """Provider URLs of the planned files that have one."""

        return tuple(item.url for item in self.files if item.url is not None)

    @property
    def provider_paths(self) -> tuple[str, ...]:
        return tuple(item.provider_path for item in self.files)

    def by_status(self, *statuses: PlannedFileStatus) -> tuple[PlannedFile, ...]:
        return tuple(item for item in self.files if item.status in statuses)

    @property
    def complete(self) -> bool:
        """True when ``load()`` with this plan's download policy retrieves nothing.

        With ``download="always"`` every file with a URL is retrieved again, and the
        newest version of a versioned file is chosen from the provider's listing.
        """

        return not self.to_retrieve and not self.by_status("remote", "unavailable", "manual")

    @property
    def to_retrieve(self) -> tuple[PlannedFile, ...]:
        """Files ``load()`` would retrieve from the provider under this plan's policy."""

        if self.download == "never":
            return ()
        if self.download == "always":
            return tuple(item for item in self.files if item.url is not None)
        return self.by_status("remote")

    def status_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.files:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts

    def to_metadata(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "time": (
                None
                if self.time is None
                else {"start": self.time.start_iso, "stop": self.time.stop_iso}
            ),
            "download": self.download,
            "parameters": _metadata_value(dict(self.parameters)),
            "files": [item.to_metadata() for item in self.files],
            "remote_directories": list(self.remote_directories),
            "notes": list(self.notes),
        }

    def __str__(self) -> str:
        lines = [f"SOPRAN plan: {self.dataset_id}"]
        if self.time is not None:
            lines.append(f"time: {self.time.start_iso} .. {self.time.stop_iso}")
        if self.download is not None:
            lines.append(f"download: {self.download}")
        for key, value in self.parameters.items():
            lines.append(f"{key}: {value}")
        counts = self.status_counts()
        summary = ", ".join(f"{status} {count}" for status, count in counts.items()) or "none"
        lines.append(f"files: {summary}")
        lines.extend(f"  [{item.status}] {item.provider_path}" for item in self.files)
        if self.remote_directories:
            lines.append("remote directories:")
            lines.extend(f"  {directory}" for directory in self.remote_directories)
        lines.extend(f"note: {note}" for note in self.notes)
        return "\n".join(lines)

    def _repr_markdown_(self) -> str:
        return "```text\n" + str(self) + "\n```"

    def show(self) -> None:
        print(str(self))


def _metadata_value(value: Any) -> Any:
    if isinstance(value, PurePath):
        return str(value)
    spec = getattr(value, "spec", None)
    if spec is not None and hasattr(spec, "to_metadata"):
        return spec.to_metadata()
    if isinstance(value, TimeRange):
        return {"start": value.start_iso, "stop": value.stop_iso}
    to_metadata = getattr(value, "to_metadata", None)
    if callable(to_metadata):
        return to_metadata()
    if isinstance(value, Mapping):
        return {str(key): _metadata_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_metadata_value(item) for item in value]
    return value


__all__ = ["PLANNED_FILE_STATUSES", "LoadPlan", "PlannedFile", "PlannedFileStatus"]
