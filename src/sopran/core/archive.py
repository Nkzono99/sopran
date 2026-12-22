"""Store-backed retrieval of individual files from an HTTPS data archive.

Every mission reader retrieves raw files through :class:`ArchiveFiles`. A file
with archive-relative path ``p`` from provider ``provider`` of mission ``mission``
lives at ``raw/<mission>/<provider>/<p>`` in the Store, its manifest records
``provider_path = p`` and the URL it came from, and downloads are written to a
temporary file (``.sopran-tmp``) that replaces the target only once complete.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, MutableMapping
from dataclasses import dataclass
from hashlib import sha256 as sha256_hash
from html.parser import HTMLParser
from http.client import HTTPException
from math import isfinite
from pathlib import Path, PurePosixPath
from re import Pattern
from shutil import copyfileobj
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
from uuid import uuid4

from sopran.core.availability import MissingReason, MissingUnit
from sopran.core.config import DownloadMode
from sopran.core.errors import DownloadError
from sopran.core.plan import PlannedFile, PlannedFileStatus
from sopran.core.store import SHARD_SIDECAR_SUFFIX, TEMP_MARKER, Store
from sopran.core.time import TimeRange

_DOWNLOAD_ERRORS = (URLError, TimeoutError, ConnectionError, HTTPException)


class _DirectoryLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        href = dict(attrs).get("href") if tag == "a" else None
        if href:
            path = unquote(urlsplit(href).path)
            if path and not path.endswith("/"):
                self.names.add(path.rsplit("/", 1)[-1])


def list_archive_files(url: str, *, timeout_seconds: float = 120.0) -> tuple[str, ...]:
    """Read file names from an archive's HTML directory listing (empty on HTTP 404)."""

    parser = _DirectoryLinks()
    try:
        with urlopen(url, timeout=timeout_seconds) as response:
            parser.feed(response.read().decode("utf-8", errors="replace"))
    except HTTPError as exc:
        if exc.code != 404:
            raise DownloadError(f"HTTP {exc.code} listing {url}") from exc
    except _DOWNLOAD_ERRORS as exc:
        raise DownloadError(f"Could not list {url}: {exc}") from exc
    return tuple(sorted(parser.names))


def newest_version(names: Iterable[str], pattern: Pattern[str]) -> str | None:
    """Select the name with the largest numeric version.

    Every capture group of ``pattern`` is a number, compared in order, so
    ``_v(\\d+)`` gives one version number and ``_v(\\d+)\\.(\\d+)\\.(\\d+)``
    compares ``X.Y.Z`` versions numerically (``v4.10.0`` is newer than ``v4.9.1``).
    """

    matches = [
        (tuple(int(group) for group in match.groups()), name)
        for name in names
        if (match := pattern.fullmatch(name))
    ]
    return max(matches)[1] if matches else None


def newest_local_version(directories: Iterable[Path], pattern: Pattern[str]) -> str | None:
    """Select the newest matching file across the local and shared directories."""

    names: set[str] = set()
    for directory in directories:
        if directory.is_dir():
            names.update(path.name for path in directory.iterdir() if path.is_file())
    return newest_version(names, pattern)


@dataclass(frozen=True)
class FileResult:
    """Outcome of retrieving one archive file: its local path, or why it is absent."""

    provider_path: str
    path: Path | None
    reason: MissingReason | None = None
    url: str | None = None

    def missing_unit(self, time: TimeRange | None = None) -> MissingUnit | None:
        if self.path is not None or self.reason is None:
            return None
        return MissingUnit(time, self.reason, self.provider_path)


@dataclass(frozen=True)
class ArchiveFiles:
    """Files of one mission from one provider, mirrored under ``raw/<mission>/<provider>/``.

    An empty ``base_url`` describes a provider without plain HTTPS links: its files
    are placed with :meth:`import_file`, plans mark absent ones ``manual`` and
    loads report them as ``manual_acquisition``.
    """

    store: Store
    mission: str
    provider: str
    base_url: str
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        if not isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")

    def path(self, relative: str) -> Path:
        """Local Store path of an archive-relative file."""

        return self.store.raw_path(*self._raw_parts(relative))

    def locations(self, relative: str) -> tuple[Path, ...]:
        """Local and shared raw locations of ``relative``, in lookup order."""

        return self.store.raw_locations(*self._raw_parts(relative))

    def raw_relative(self, relative: str) -> str:
        """Store-root-relative POSIX path, as written in manifests and plans."""

        return "/".join(("raw", *self._raw_parts(relative)))

    def url(self, relative: str) -> str:
        self._raw_parts(relative)
        return self.base_url + relative

    def _source_url(self, relative: str, url: str | None) -> str | None:
        if url:
            return url
        return self.url(relative) if self.base_url else None

    def import_file(
        self,
        source: Path | str,
        relative: str,
        *,
        data_version: str | None = None,
        overwrite: bool = False,
    ) -> Path:
        """Copy a file obtained outside SOPRAN to the Store path of ``relative``.

        See :meth:`sopran.core.store.Store.import_raw_file`.
        """

        record = self.store.import_raw_file(
            source,
            mission=self.mission,
            provider=self.provider,
            provider_path=relative,
            data_version=data_version,
            download_url=self._source_url(relative, None),
            overwrite=overwrite,
        )
        return record.path

    def _raw_parts(self, relative: str) -> tuple[str, ...]:
        parts = PurePosixPath(relative)
        if (
            not parts.parts
            or parts.is_absolute()
            or ".." in parts.parts
            or ":" in relative
            or "\\" in relative
        ):
            raise ValueError(f"Expected an archive-relative path: {relative!r}")
        return self.mission, self.provider, *parts.parts

    # Planning: local filesystem checks only.

    def status(self, relative: str, *, url: str | None = None) -> PlannedFileStatus:
        local, *shared = self.locations(relative)
        if local.is_file():
            return "local"
        if any(path.is_file() for path in shared):
            return "shared"
        return "remote" if self._source_url(relative, url) else "manual"

    def planned(
        self,
        relative: str,
        *,
        time: TimeRange | None = None,
        role: str = "data",
        url: str | None = None,
        note: str | None = None,
    ) -> PlannedFile:
        """Plan entry for one archive file."""

        resolved_url = self._source_url(relative, url)
        return PlannedFile(
            provider_path=relative,
            status=self.status(relative, url=resolved_url),
            url=resolved_url,
            raw_path=self.raw_relative(relative),
            time=time,
            role=role,
            note=note,
        )

    def planned_versioned(
        self,
        directory: str,
        pattern: Pattern[str],
        display: str,
        *,
        time: TimeRange | None = None,
        role: str = "data",
    ) -> PlannedFile:
        """Plan entry for the newest version of a file chosen from a directory listing.

        ``display`` is the file-name pattern shown when no version is local, such
        as ``ac_h0_mfi_20080101_v*.cdf``.
        """

        name = newest_local_version(self.locations(directory), pattern)
        if name is not None:
            return self.planned(f"{directory}/{name}", time=time, role=role)
        relative = f"{directory}/{display}"
        return PlannedFile(
            provider_path=relative,
            status="remote" if self.base_url else "manual",
            url=f"{self.base_url}{directory}/" if self.base_url else None,
            raw_path=self.raw_relative(relative),
            time=time,
            role=role,
            note="newest version chosen from the provider's directory listing",
        )

    # Retrieval.

    def fetch(
        self,
        relative: str,
        *,
        download: DownloadMode,
        url: str | None = None,
        sha256: str | None = None,
        check: Callable[[Path], object] | None = None,
        data_version: str | None = None,
    ) -> Path | None:
        """Local path of ``relative``, retrieving it per ``download``; ``None`` when absent."""

        return self.resolve(
            relative,
            download=download,
            url=url,
            sha256=sha256,
            check=check,
            data_version=data_version,
        ).path

    def resolve(
        self,
        relative: str,
        *,
        download: DownloadMode,
        url: str | None = None,
        sha256: str | None = None,
        check: Callable[[Path], object] | None = None,
        data_version: str | None = None,
    ) -> FileResult:
        """Retrieve ``relative`` per ``download`` and say why when it is absent.

        ``never`` reads only the Store (``not_downloaded`` otherwise), ``missing``
        retrieves files the Store lacks and ``always`` retrieves again. A provider
        HTTP 404 gives ``not_in_archive``; a file without a URL that the Store
        lacks gives ``manual_acquisition``; other failures raise
        :class:`~sopran.core.errors.DownloadError` and keep any previous file.
        ``sha256`` and ``check`` (called with the downloaded temporary file) are
        verified before the file replaces the Store copy.
        """

        parts = self._raw_parts(relative)
        source_url = self._source_url(relative, url)
        if source_url is None:
            # Nothing to retrieve from: use the Store copy whatever the policy.
            target = self.store.raw_input_path(*parts)
            if target.is_file():
                if sha256 is not None:
                    _check_registered_checksum(target, sha256)
                return FileResult(relative, target)
            return FileResult(relative, None, "manual_acquisition")
        if download == "always":
            target = self.store.raw_path(*parts)
        else:
            target = self.store.raw_input_path(*parts)
            if target.is_file():
                if sha256 is not None:
                    _check_registered_checksum(target, sha256)
                return FileResult(relative, target, url=source_url)
        if download == "never":
            return FileResult(relative, None, "not_downloaded", source_url)
        if not self._download(source_url, target, sha256=sha256, check=check):
            return FileResult(relative, None, "not_in_archive", source_url)
        self.store.register_raw_file(
            target.relative_to(self.store.raw_path()),
            mission=self.mission,
            provider=self.provider,
            provider_path=relative,
            download_url=source_url,
            data_version=data_version,
        )
        return FileResult(relative, target, url=source_url)

    def resolve_versioned(
        self,
        directory: str,
        pattern: Pattern[str],
        *,
        download: DownloadMode,
        listings: MutableMapping[str, tuple[str, ...]] | None = None,
        display: str | None = None,
    ) -> FileResult:
        """Retrieve the newest version matching ``pattern`` in ``directory``.

        Local versions are used unless ``download="always"``. ``listings`` caches
        directory listings across calls of one load.
        """

        shown = f"{directory}/{display or pattern.pattern}"
        if download != "always" or not self.base_url:
            name = newest_local_version(self.locations(directory), pattern)
            if name is not None:
                local_policy: DownloadMode = "never" if download == "never" else "missing"
                return self.resolve(f"{directory}/{name}", download=local_policy)
        if not self.base_url:
            return FileResult(shown, None, "manual_acquisition")
        if download == "never":
            return FileResult(shown, None, "not_downloaded", f"{self.base_url}{directory}/")
        cache = listings if listings is not None else {}
        if directory not in cache:
            cache[directory] = list_archive_files(
                f"{self.base_url}{directory}/", timeout_seconds=self.timeout_seconds
            )
        name = newest_version(cache[directory], pattern)
        if name is None:
            return FileResult(shown, None, "not_in_archive", f"{self.base_url}{directory}/")
        return self.resolve(f"{directory}/{name}", download=download)

    def _download(
        self,
        url: str,
        target: Path,
        *,
        sha256: str | None,
        check: Callable[[Path], object] | None,
    ) -> bool:
        """Download ``url`` to ``target`` atomically; ``False`` on HTTP 404."""

        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = temporary_download_path(target)
        temporary.touch(exist_ok=False)
        try:
            try:
                with urlopen(url, timeout=self.timeout_seconds) as response:
                    if response.headers.get("Content-Range") is not None:
                        raise DownloadError(f"Expected a full archive file: {url}")
                    expected = response.headers.get("Content-Length")
                    with temporary.open("wb") as out:
                        copyfileobj(response, out)
                        written = out.tell()
            except HTTPError as exc:
                if exc.code == 404:
                    return False
                raise DownloadError(f"HTTP {exc.code} retrieving {url}") from exc
            except (*_DOWNLOAD_ERRORS, OSError) as exc:
                raise DownloadError(f"Could not retrieve {url}: {exc}") from exc
            if expected is not None and written != int(expected):
                raise DownloadError(f"Incomplete archive download: {url}")
            if sha256 is not None:
                actual = file_sha256(temporary)
                if actual != sha256.lower().removeprefix("sha256:"):
                    raise DownloadError(
                        f"{url} does not match its registered SHA-256: expected {sha256}, "
                        f"got {actual}. The provider may have replaced the file; the Store "
                        "copy was left unchanged."
                    )
            if check is not None:
                check(temporary)
            # The old manifest describes the old content: drop it before replacing the
            # file, so a failed registration leaves an unregistered file, not a wrong one.
            target.with_name(target.name + SHARD_SIDECAR_SUFFIX).unlink(missing_ok=True)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return True


def _check_registered_checksum(path: Path, sha256: str) -> None:
    """Refuse a Store copy whose manifest records content other than ``sha256``."""

    import json

    sidecar = path.with_name(path.name + SHARD_SIDECAR_SUFFIX)
    try:
        recorded = json.loads(sidecar.read_text(encoding="utf-8")).get("checksum")
    except (FileNotFoundError, ValueError, AttributeError):
        return
    expected = sha256.lower().removeprefix("sha256:")
    if isinstance(recorded, str) and recorded.lower().removeprefix("sha256:") != expected:
        raise DownloadError(
            f"The Store copy {path} was registered with SHA-256 {recorded}, not the expected "
            f"{expected}. Retrieve it again with download='always'."
        )


def temporary_download_path(target: Path) -> Path:
    """Unused sibling path of ``target`` carrying the Store temporary marker."""

    for _ in range(100):
        temporary = target.with_name(f"{uuid4().hex}{TEMP_MARKER}")
        if not temporary.exists():
            return temporary
    raise FileExistsError(f"Could not allocate a temporary download path for {target}")


def file_sha256(path: Path) -> str:
    digest = sha256_hash()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def versioned_name_pattern(stem: str, suffix: str) -> Pattern[str]:
    """Pattern for ``<stem>_v<NN><suffix>`` file names with the version in group 1."""

    return re.compile(rf"{re.escape(stem)}_v(\d+){re.escape(suffix)}")


__all__ = [
    "ArchiveFiles",
    "FileResult",
    "file_sha256",
    "list_archive_files",
    "newest_local_version",
    "newest_version",
    "temporary_download_path",
    "versioned_name_pattern",
]
