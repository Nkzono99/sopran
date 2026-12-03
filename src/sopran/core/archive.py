"""Store-backed retrieval of individual files from an HTTPS data archive."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from re import Pattern
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen

from sopran.core.config import DownloadMode
from sopran.core.errors import DownloadError
from sopran.core.store import TEMP_MARKER, Store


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


def list_archive_files(url: str) -> tuple[str, ...]:
    """Read file names from an archive's HTML directory listing."""

    parser = _DirectoryLinks()
    try:
        with urlopen(url, timeout=120) as response:
            parser.feed(response.read().decode("utf-8", errors="replace"))
    except HTTPError as exc:
        if exc.code != 404:
            raise DownloadError(f"HTTP {exc.code} listing {url}") from exc
    except (URLError, TimeoutError) as exc:
        raise DownloadError(f"Could not list {url}: {exc}") from exc
    return tuple(sorted(parser.names))


def newest_version(names: Iterable[str], pattern: Pattern[str]) -> str | None:
    """Select the maximum numeric version in capture group 1."""

    matches = [(int(match[1]), name) for name in names if (match := pattern.fullmatch(name))]
    return max(matches)[1] if matches else None


def newest_local_version(directories: Iterable[Path], pattern: Pattern[str]) -> str | None:
    """Select the newest matching file in the first directory that contains one."""

    for directory in directories:
        name = newest_version(
            (path.name for path in directory.glob("*") if path.is_file()), pattern
        )
        if name is not None:
            return name
    return None


@dataclass(frozen=True)
class ArchiveFiles:
    store: Store
    mission: str
    provider: str
    base_url: str

    def path(self, relative: str) -> Path:
        return self.store.raw_path(*self._raw_parts(relative))

    def locations(self, relative: str) -> tuple[Path, ...]:
        return self.store.raw_locations(*self._raw_parts(relative))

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

    def fetch(
        self, relative: str, *, download: DownloadMode, url: str | None = None
    ) -> Path | None:
        parts = self._raw_parts(relative)
        if download == "always":
            target = self.store.raw_path(*parts)
        else:
            target = self.store.raw_input_path(*parts)
            if target.is_file():
                return target
        if download == "never":
            return None
        url = url or self.base_url + relative
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with (
                urlopen(url, timeout=120) as response,
                NamedTemporaryFile(dir=target.parent, suffix=TEMP_MARKER, delete=False) as out,
            ):
                temporary = Path(out.name)
                if response.headers.get("Content-Range") is not None:
                    raise DownloadError(f"Expected a full archive file: {url}")
                copyfileobj(response, out)
                expected = response.headers.get("Content-Length")
                if expected is not None and out.tell() != int(expected):
                    raise DownloadError(f"Incomplete archive download: {url}")
            temporary.replace(target)
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise DownloadError(f"HTTP {exc.code} retrieving {url}") from exc
        except (URLError, TimeoutError) as exc:
            raise DownloadError(f"Could not retrieve {url}: {exc}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.store.register_raw_file(
            target.relative_to(self.store.raw_path()),
            mission=self.mission,
            provider=self.provider,
            provider_path=relative,
            download_url=url,
        )
        return target
