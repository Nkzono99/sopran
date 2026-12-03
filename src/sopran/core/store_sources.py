"""Content identity and portable input references for Store manifests."""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


def split_store_source_files(
    root: Path, source_files: tuple[str, ...]
) -> tuple[tuple[str, ...], tuple[dict[str, Any], ...]]:
    """Root-relative paths of sources in the Store and content references of the rest."""
    if not source_files:
        return (), ()
    resolved_root = root.resolve()
    inside: list[str] = []
    external: list[dict[str, Any]] = []
    for source in map(str, source_files):
        relative = _store_relative_source(resolved_root, source)
        if relative is None:
            external.append(_external_source_reference(source))
        else:
            inside.append(relative)
    return tuple(inside), tuple(external)


def _is_absolute_source(source: str) -> bool:
    # Manifests may come from another OS, so accept both path flavours.
    return PurePosixPath(source).is_absolute() or PureWindowsPath(source).is_absolute()


def _store_relative_source(resolved_root: Path, source: str) -> str | None:
    """Root-relative POSIX path of ``source``, or ``None`` when it is outside the Store."""
    if not _is_absolute_source(source):
        return Path(source).as_posix()
    path = Path(source)
    if not path.is_absolute():
        return None
    try:
        return path.resolve().relative_to(resolved_root).as_posix()
    except (OSError, ValueError):
        return None


def _is_external_source(resolved_root: Path, source: str) -> bool:
    return _store_relative_source(resolved_root, source) is None


def _external_source_reference(source: str) -> dict[str, Any]:
    """Name, checksum and size of a file outside the Store; never its location."""
    try:
        return file_content_reference(source)
    except OSError:
        name = PureWindowsPath(source).name if "\\" in source else PurePosixPath(source).name
        return {"name": name, "checksum": None, "size_bytes": None}


def _unique_references(
    references: tuple[dict[str, Any], ...],
) -> tuple[dict[str, Any], ...]:
    unique: list[dict[str, Any]] = []
    for reference in references:
        if reference not in unique:
            unique.append(dict(reference))
    return tuple(unique)


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


@lru_cache(maxsize=4096)
def _cached_content_reference(path: str, size: int, mtime_ns: int) -> tuple[str, str, int]:
    return Path(path).name, _sha256_file(Path(path)), size


def file_content_reference(path: Path | str) -> dict[str, Any]:
    """Machine-independent identity of a file: name, sha256 checksum and size."""
    target = Path(path).resolve()
    stat = target.stat()
    name, checksum, size = _cached_content_reference(str(target), stat.st_size, stat.st_mtime_ns)
    return {"name": name, "checksum": checksum, "size_bytes": size}
