"""Canonical raw layout of a Store and migration of files stored under older layouts.

Every raw file lives at ``raw/<mission>/<provider>/<provider_path>``, where
``provider_path`` is the file's path in the provider's archive and is recorded in
the file's manifest (``<file>.sopran.json``). Files written by earlier versions
under other directories are moved there by :func:`plan_raw_migration` and
:func:`apply_raw_migration`. A file's location comes from a rule its mission
registered with :func:`register_raw_layout_rule`, or else from its manifest.
Dataset manifests that cite moved files are rewritten, and a journal records every
change so that :func:`revert_raw_migration` can undo it.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sopran.core.store import BACKUP_MARKER, SHARD_SIDECAR_SUFFIX, TEMP_MARKER

_DATASET_LAYERS = ("normalized", "features", "models", "databases")
_JOURNAL_VERSION = 2


@dataclass(frozen=True)
class RawLocation:
    """Canonical identity of a raw file: mission, provider and archive path."""

    mission: str
    provider: str
    provider_path: str
    download_url: str | None = None
    data_version: str | None = None

    def __post_init__(self) -> None:
        path = PurePosixPath(self.provider_path)
        if (
            not path.parts
            or path.is_absolute()
            or ".." in path.parts
            or "\\" in self.provider_path
            or ":" in self.provider_path
        ):
            raise ValueError(f"provider_path must be archive-relative: {self.provider_path!r}")
        for name, value in (("mission", self.mission), ("provider", self.provider)):
            if (
                not value
                or value != value.strip()
                or any(char in value for char in '/\\:*?"<>|')
                or value in (".", "..")
            ):
                raise ValueError(f"{name} must be one portable path component: {value!r}")

    @property
    def relative(self) -> str:
        """Path below ``raw/``."""

        return f"{self.mission}/{self.provider}/{self.provider_path}"


#: ``rule(path, manifest)`` returns the canonical location of the raw file at
#: ``path`` (relative to ``raw/``, with its manifest or ``None``), or ``None``
#: when the rule does not apply.
RawLayoutRule = Callable[[PurePosixPath, Mapping[str, Any] | None], RawLocation | None]
_RULES: dict[str, list[RawLayoutRule]] = {}


def register_raw_layout_rule(directory: str, rule: RawLayoutRule) -> None:
    """Register a rule for files below ``raw/<directory>/`` (the first component)."""

    rules = _RULES.setdefault(directory, [])
    if rule not in rules:
        rules.append(rule)


def prefix_rule(
    old_prefix: str,
    *,
    mission: str,
    provider: str,
    provider_prefix: str = "",
    base_url: str | None = None,
) -> RawLayoutRule:
    """Rule moving ``raw/<old_prefix>/<rest>`` below ``raw/<mission>/<provider>/``.

    The new path is ``<provider_prefix><rest>``.

    ``base_url + provider_path`` reconstructs the download URL of files that have no
    manifest.
    """

    old = PurePosixPath(old_prefix)

    def rule(path: PurePosixPath, manifest: Mapping[str, Any] | None) -> RawLocation | None:
        if path.parts[:2] == (mission, provider):
            return None
        if path.parts[: len(old.parts)] != old.parts or len(path.parts) <= len(old.parts):
            return None
        rest = PurePosixPath(*path.parts[len(old.parts) :]).as_posix()
        provider_path = f"{provider_prefix}{rest}"
        url = (manifest or {}).get("download_url") or (
            None if base_url is None else base_url + provider_path
        )
        return RawLocation(
            mission,
            provider,
            provider_path,
            download_url=url,
            data_version=(manifest or {}).get("version"),
        )

    return rule


@dataclass(frozen=True)
class RawMove:
    source: str
    target: str
    location: RawLocation
    has_manifest: bool


@dataclass(frozen=True)
class RawMigrationPlan:
    """Moves that bring a raw directory to the canonical layout."""

    raw_root: Path
    moves: tuple[RawMove, ...] = ()
    conflicts: tuple[str, ...] = ()
    unmanaged: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not self.moves

    def to_metadata(self) -> dict[str, Any]:
        return {
            "raw_root": self.raw_root.as_posix(),
            "moves": [
                {"source": move.source, "target": move.target, "manifest": move.has_manifest}
                for move in self.moves
            ],
            "conflicts": list(self.conflicts),
            "unmanaged": list(self.unmanaged),
        }


@dataclass(frozen=True)
class RawMigrationResult:
    plan: RawMigrationPlan
    journal: Path | None
    rewritten_manifests: tuple[str, ...] = field(default=())

    def to_metadata(self) -> dict[str, Any]:
        return {
            **self.plan.to_metadata(),
            "journal": None if self.journal is None else self.journal.as_posix(),
            "rewritten_manifests": list(self.rewritten_manifests),
        }


def canonical_location(
    path: PurePosixPath, manifest: Mapping[str, Any] | None
) -> RawLocation | None:
    """Location of the raw file at ``path`` (below ``raw/``) under the canonical layout."""

    recorded = _manifest_location(manifest)
    if recorded is not None and recorded.relative == path.as_posix():
        return recorded
    for rule in _RULES.get(path.parts[0], ()):
        location = rule(path, manifest)
        if location is not None:
            return location
    return recorded


def _manifest_location(manifest: Mapping[str, Any] | None) -> RawLocation | None:
    if manifest is None:
        return None
    mission, provider, provider_path = (
        manifest.get("mission"),
        manifest.get("provider"),
        manifest.get("provider_path"),
    )
    if not (isinstance(mission, str) and isinstance(provider, str)):
        return None
    if not isinstance(provider_path, str):
        return None
    try:
        return RawLocation(
            mission,
            provider,
            provider_path,
            download_url=manifest.get("download_url"),
            data_version=manifest.get("version"),
        )
    except ValueError:
        return None


def plan_raw_migration(raw_root: Path | str) -> RawMigrationPlan:
    """Moves needed under ``raw_root``; nothing is changed."""

    root = Path(raw_root).resolve()
    moves: list[RawMove] = []
    conflicts: list[str] = []
    unmanaged: list[str] = []
    if not root.is_dir():
        return RawMigrationPlan(root)
    targets: set[str] = set()
    resolved_root = root.resolve()
    for file in sorted(root.rglob("*")):
        if not file.is_file() or _skipped(file, root):
            continue
        relative = PurePosixPath(file.relative_to(root).as_posix())
        manifest = _read_manifest(file)
        location = canonical_location(relative, manifest)
        if location is None:
            unmanaged.append(relative.as_posix())
            continue
        if location.relative == relative.as_posix():
            continue
        destination = root / location.relative
        if resolved_root not in destination.resolve().parents:
            conflicts.append(f"{relative.as_posix()} -> {location.relative} (outside raw/)")
            continue
        key = os.path.normcase(location.relative)
        if destination.exists() or _sidecar(destination).exists() or key in targets:
            conflicts.append(f"{relative.as_posix()} -> {location.relative}")
            continue
        targets.add(key)
        moves.append(
            RawMove(relative.as_posix(), location.relative, location, manifest is not None)
        )
    return RawMigrationPlan(root, tuple(moves), tuple(conflicts), tuple(unmanaged))


def apply_raw_migration(
    plan: RawMigrationPlan,
    *,
    store_root: Path | str | None = None,
    journal: Path | str | None = None,
) -> RawMigrationResult:
    """Move files and manifests, rewrite dataset manifests that cite them, keep a journal.

    Run it while no job writes to the Store. ``store_root`` (the Store whose
    ``raw/`` is ``plan.raw_root``) enables rewriting dataset manifests. Every change
    is appended to the journal (JSON lines, default
    ``<store_root>/registry/raw-migration-<UTC time>.jsonl``) *before* it is made,
    so :func:`revert_raw_migration` can undo a migration that stopped part way.
    Moves never overwrite: a destination that appeared after planning stops the
    migration with :class:`FileExistsError`.
    """

    from sopran.core.store import _sha256_file, _write_json

    store = None if store_root is None else Path(store_root).resolve()
    journal_path = _journal_path(journal, store, plan.raw_root)
    renames: dict[str, str] = {}
    rewritten: list[str] = []
    if not plan.moves:
        return RawMigrationResult(plan, None)
    with _Journal(journal_path, plan.raw_root, store) as log:
        for move in plan.moves:
            source = plan.raw_root / move.source
            target = plan.raw_root / move.target
            if _sidecar(target).exists():
                raise FileExistsError(f"Refusing to overwrite {_sidecar(target)}")
            checksum = _sha256_file(source)
            old_manifest = _read_manifest(source)
            manifest = dict(old_manifest or {})
            manifest.update(
                path=f"raw/{move.target}",
                filename=target.name,
                mission=move.location.mission,
                provider=move.location.provider,
                provider_path=move.location.provider_path,
            )
            if manifest.get("download_url") is None:
                manifest["download_url"] = move.location.download_url
            if old_manifest is None:
                manifest.update(
                    version=move.location.data_version,
                    acquired_at=_mtime_iso(source),
                    checksum=checksum,
                    size_bytes=source.stat().st_size,
                    migrated_without_manifest=True,
                )
            log.write(
                {
                    "kind": "move",
                    "source": move.source,
                    "target": move.target,
                    "manifest": old_manifest,
                    "checksum": checksum,
                }
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            _move_new(source, target)
            _write_json(_sidecar(target), dict(sorted(manifest.items())))
            _sidecar(source).unlink(missing_ok=True)
            renames[f"raw/{move.source}"] = f"raw/{move.target}"
            _prune_empty(source.parent, plan.raw_root)
        if store is not None:
            rewritten = _rewrite_dataset_manifests(store, renames, log)
    return RawMigrationResult(plan, journal_path, tuple(rewritten))


@dataclass(frozen=True)
class RawRevertResult:
    moved_back: int
    restored_manifests: int
    conflicts: tuple[str, ...] = ()

    def to_metadata(self) -> dict[str, Any]:
        return {
            "moved_back": self.moved_back,
            "restored_manifests": self.restored_manifests,
            "conflicts": list(self.conflicts),
        }


def revert_raw_migration(journal: Path | str) -> RawRevertResult:
    """Undo a migration recorded in ``journal``, including one that stopped part way.

    A dataset manifest is restored only while it still holds the migrated content,
    and a file is moved back only when its old path is free; anything else is
    reported as a conflict and left alone.
    """

    from sopran.core.store import _write_json

    lines = Path(journal).read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    raw_root = Path(header["raw_root"])
    entries = [json.loads(line) for line in lines[1:] if line.strip()]
    conflicts: list[str] = []
    # Keep both data and manifest references intact if the migrated raw was replaced.
    from sopran.core.store_sources import _sha256_file

    for entry in entries:
        if entry["kind"] == "move" and entry.get("checksum"):
            target = raw_root / entry["target"]
            if (
                target.is_file()
                and not (raw_root / entry["source"]).exists()
                and _sha256_file(target) != entry["checksum"]
            ):
                conflicts.append(f"{entry['target']} (changed after migration)")
    if conflicts:
        return RawRevertResult(0, 0, tuple(conflicts))
    restored = 0
    for entry in reversed([item for item in entries if item["kind"] == "manifest"]):
        path = Path(entry["absolute_path"])
        if not path.is_file():
            conflicts.append(f"{entry['path']} (missing)")
            continue
        current = _text_sha256(path.read_text(encoding="utf-8"))
        if current == entry["original_sha256"]:
            continue
        if current != entry["rewritten_sha256"]:
            conflicts.append(f"{entry['path']} (changed after migration)")
            continue
        _replace_text(path, entry["original"])
        restored += 1
    moved = 0
    for entry in reversed([item for item in entries if item["kind"] == "move"]):
        source = raw_root / entry["source"]
        target = raw_root / entry["target"]
        if source.exists() and not target.exists():
            continue
        if not target.exists():
            conflicts.append(f"{entry['target']} (missing)")
            continue
        if source.exists():
            conflicts.append(f"{entry['source']} (old path is occupied)")
            continue
        source.parent.mkdir(parents=True, exist_ok=True)
        _move_new(target, source)
        _sidecar(target).unlink(missing_ok=True)
        if entry["manifest"] is not None:
            _write_json(_sidecar(source), entry["manifest"])
        _prune_empty(target.parent, raw_root)
        moved += 1
    return RawRevertResult(moved, restored, tuple(conflicts))


class _Journal:
    """Append-only JSON-lines journal written before each change."""

    def __init__(self, path: Path, raw_root: Path, store: Path | None) -> None:
        self.path = path
        self.header = {
            "version": _JOURNAL_VERSION,
            "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "raw_root": raw_root.as_posix(),
            "store_root": None if store is None else store.as_posix(),
        }

    def __enter__(self) -> _Journal:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("x", encoding="utf-8")
        self.write(self.header)
        return self

    def write(self, entry: Mapping[str, Any]) -> None:
        self.stream.write(json.dumps(entry, sort_keys=True) + "\n")
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def __exit__(self, *_exc: object) -> None:
        self.stream.close()


def _move_new(source: Path, target: Path) -> None:
    """Move ``source`` to ``target`` without replacing an existing file."""

    if target.exists():
        raise FileExistsError(f"Refusing to overwrite {target}")
    if os.name == "nt":
        os.rename(source, target)  # fails when the target exists
        return
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        from shutil import copyfileobj, copystat

        with source.open("rb") as incoming:
            outgoing = target.open("xb")
            try:
                with outgoing:
                    copyfileobj(incoming, outgoing)
                copystat(source, target)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
    os.unlink(source)


def _rewrite_dataset_manifests(
    store_root: Path, renames: Mapping[str, str], log: _Journal
) -> list[str]:
    if not renames:
        return []
    rewritten: list[str] = []
    for layer in _DATASET_LAYERS:
        base = store_root / layer
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.json")):
            if _skipped(path, store_root):
                continue
            original = path.read_text(encoding="utf-8")
            try:
                payload = json.loads(original)
            except ValueError:
                continue
            updated, changed = _rename_strings(payload, renames, store_root)
            if not changed:
                continue
            text = json.dumps(updated, indent=2, sort_keys=True) + "\n"
            relative = path.relative_to(store_root).as_posix()
            log.write(
                {
                    "kind": "manifest",
                    "path": relative,
                    "absolute_path": path.as_posix(),
                    "original": original,
                    "original_sha256": _text_sha256(original),
                    "rewritten_sha256": _text_sha256(text),
                }
            )
            _replace_text(path, text)
            rewritten.append(relative)
    return rewritten


def _replace_text(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + TEMP_MARKER)
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _text_sha256(text: str) -> str:
    from hashlib import sha256

    return sha256(text.encode("utf-8")).hexdigest()


def _rename_strings(value: Any, renames: Mapping[str, str], store_root: Path) -> tuple[Any, bool]:
    """Replace exact Store-relative raw paths and absolute paths inside ``store_root``."""

    if isinstance(value, str):
        normalized = value.replace("\\", "/")
        new = renames.get(normalized)
        if new is not None:
            return new, True
        root = store_root.as_posix().rstrip("/") + "/"
        if os.path.normcase(normalized).startswith(os.path.normcase(root)):
            relative = normalized[len(root) :]
            new = renames.get(relative)
            if new is None:
                folded = {os.path.normcase(old): item for old, item in renames.items()}
                new = folded.get(os.path.normcase(relative))
            if new is not None:
                return normalized[: len(root)] + new, True
        return value, False
    if isinstance(value, list):
        items = [_rename_strings(item, renames, store_root) for item in value]
        return [item for item, _ in items], any(changed for _, changed in items)
    if isinstance(value, dict):
        pairs = {key: _rename_strings(item, renames, store_root) for key, item in value.items()}
        return {key: item for key, (item, _) in pairs.items()}, any(
            changed for _, changed in pairs.values()
        )
    return value, False


def _skipped(path: Path, root: Path) -> bool:
    if path.name.endswith(SHARD_SIDECAR_SUFFIX):
        return True
    parts = path.relative_to(root).parts
    return any(TEMP_MARKER in part or BACKUP_MARKER in part for part in parts)


def _sidecar(path: Path) -> Path:
    return path.with_name(path.name + SHARD_SIDECAR_SUFFIX)


def _read_manifest(path: Path) -> dict[str, Any] | None:
    sidecar = _sidecar(path)
    if not sidecar.is_file():
        return None
    try:
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _prune_empty(directory: Path, root: Path) -> None:
    current = directory
    while current != root and root in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def _mtime_iso(path: Path) -> str:
    stamp = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def _journal_path(journal: Path | str | None, store: Path | None, raw_root: Path) -> Path:
    if journal is not None:
        return Path(journal)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    base = store / "registry" if store is not None else raw_root.parent
    return base / f"raw-migration-{stamp}.jsonl"


__all__ = [
    "RawLayoutRule",
    "RawLocation",
    "RawMigrationPlan",
    "RawMigrationResult",
    "RawMove",
    "RawRevertResult",
    "apply_raw_migration",
    "canonical_location",
    "plan_raw_migration",
    "prefix_rule",
    "register_raw_layout_rule",
    "revert_raw_migration",
]
