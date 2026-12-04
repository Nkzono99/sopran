from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import InitVar, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import Any, cast
from uuid import uuid4

from sopran.core.config import resolve_store_roots
from sopran.core.errors import DatasetNotFoundError, DownloadError
from sopran.core.schema import InstrumentSchema, VariableSchema, validate_schema
from sopran.core.store_sources import (
    _is_external_source,
    _sha256_file,
    _unique_references,
    split_store_source_files,
)
from sopran.core.store_sources import (
    file_content_reference as file_content_reference,
)
from sopran.core.time import TimeRange, period

_LAYERS = ("raw", "normalized", "features", "models", "databases")
_DATASET_SCHEMA_VERSION = "0.1"
_DATASET_STATUSES = ("scratch", "candidate", "adopted", "deprecated")
_CATALOG_SHARD_STATUSES = ("pending", "running", "complete", "failed", "skipped")
_SHARD_FIELDS = ("path", "schema_version", "start", "stop", "row_count", "checksum", "status")

# Sync contract: everything under the Store root is addressed by root-relative
# paths; files with these markers, ``registry/``, ``cache/`` and dataset ``work/``
# directories are machine-local and never synchronized.
TEMP_MARKER = ".sopran-tmp"
BACKUP_MARKER = ".sopran-bak"
# Each shard ``<path>`` has ``<path>.sopran.json``; these sidecars are the source of
# truth, and ``catalog.parquet`` is an index rebuilt from them.
SHARD_SIDECAR_SUFFIX = ".sopran.json"
LOCAL_DIRECTORIES = ("registry", "cache")
DATASET_WORK_DIRECTORY = "work"
SYNC_EXCLUDES = (
    f"*{TEMP_MARKER}*",
    f"*{BACKUP_MARKER}*",
    "/registry/",
    "/cache/",
    f"{DATASET_WORK_DIRECTORY}/",
)


@dataclass(frozen=True)
class Store:
    """Filesystem roots used by SOPRAN data discovery and products."""

    root: Path | str | None = None
    cache_root: Path | str | None = None
    shared_raw_root: Path | str | None = field(default=None, kw_only=True)
    project_root: InitVar[Path | None] = field(default=None, kw_only=True)

    def __post_init__(self, project_root: Path | None) -> None:
        root, cache_root, shared_raw_root = resolve_store_roots(
            self.root,
            self.cache_root,
            project_root=project_root,
            shared_raw_root=self.shared_raw_root,
        )
        object.__setattr__(self, "root", root)
        object.__setattr__(self, "cache_root", cache_root)
        object.__setattr__(self, "shared_raw_root", shared_raw_root)

    @property
    def _root(self) -> Path:
        return cast(Path, self.root)

    @property
    def _cache_root(self) -> Path:
        return cast(Path, self.cache_root)

    def raw_path(self, *parts: str) -> Path:
        return self._root.joinpath("raw", *parts)

    def raw_locations(self, *parts: str) -> tuple[Path, ...]:
        """Return corresponding local and shared raw paths in lookup order."""
        relative = Path(*parts)
        if relative.anchor or ".." in relative.parts:
            raise ValueError(f"Expected a path relative to the raw directory: {relative}")
        local = self.raw_path(*parts)
        if self.shared_raw_root is None:
            return (local,)
        return local, Path(self.shared_raw_root) / relative

    def raw_input_path(self, *parts: str) -> Path:
        """Return a local raw path, copying the file from the share on a local miss."""
        local, *other = self.raw_locations(*parts)
        if other and not local.is_file():
            self._copy_shared_raw(other[0], local)
        return local

    def _copy_shared_raw(self, source: Path, target: Path) -> None:
        try:
            if not source.is_file():
                return
            stream = source.open("rb")
        except OSError:
            # The share can be disconnected while the local Store is in use.
            return

        with stream:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary: Path | None = None
            try:
                with NamedTemporaryFile(dir=target.parent, suffix=TEMP_MARKER, delete=False) as out:
                    temporary = Path(out.name)
                    size = os.fstat(stream.fileno()).st_size
                    copyfileobj(stream, out)
                    if out.tell() != size:
                        raise DownloadError(f"Shared raw file changed size during copy: {source}")
                source_manifest = source.with_name(source.name + SHARD_SIDECAR_SUFFIX)
                try:
                    manifest = json.loads(source_manifest.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    manifest = None
                except ValueError as exc:
                    raise DownloadError(f"Invalid shared raw manifest: {source_manifest}") from exc
                else:
                    if (
                        not isinstance(manifest, dict)
                        or manifest.get("path") != target.relative_to(self._root).as_posix()
                        or manifest.get("checksum") != _sha256_file(temporary)
                    ):
                        raise DownloadError(
                            f"Shared raw file does not match its manifest: {source}"
                        )
                if target.is_file():
                    return
                temporary.replace(target)
                target_manifest = target.with_name(target.name + SHARD_SIDECAR_SUFFIX)
                if manifest is None:
                    target_manifest.unlink(missing_ok=True)
                else:
                    _write_json(target_manifest, manifest)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

    def normalized_path(self, *parts: str) -> Path:
        return self._root.joinpath("normalized", *parts)

    def features_path(self, *parts: str) -> Path:
        return self._root.joinpath("features", *parts)

    def models_path(self, *parts: str) -> Path:
        return self._root.joinpath("models", *parts)

    def database_path(self, *parts: str) -> Path:
        return self._root.joinpath("databases", *parts)

    def registry_path(self, *parts: str) -> Path:
        return self._root.joinpath("registry", *parts)

    def raw_file(self, path: Path | str) -> RawFileRecord:
        raw_file = _resolve_raw_file(self._root, path)
        manifest_path = raw_file.with_name(f"{raw_file.name}.sopran.json")
        if not raw_file.exists():
            raise FileNotFoundError(f"Raw file not found: {raw_file}")
        if not manifest_path.exists():
            raise FileNotFoundError(f"Raw file manifest not found: {manifest_path}")
        return RawFileRecord(path=raw_file, manifest_path=manifest_path)

    def register_raw_file(
        self,
        path: Path | str,
        *,
        mission: str,
        provider: str,
        provider_path: str | None = None,
        data_version: str | None = None,
        download_url: str | None = None,
        acquired_at: str | None = None,
        overwrite: bool = True,
    ) -> RawFileRecord:
        raw_file = _resolve_raw_file(self._root, path)
        if not raw_file.exists():
            raise FileNotFoundError(f"Raw file not found: {raw_file}")
        manifest_path = raw_file.with_name(f"{raw_file.name}.sopran.json")
        if not overwrite and manifest_path.is_file():
            return RawFileRecord(path=raw_file, manifest_path=manifest_path)
        manifest = {
            "path": raw_file.relative_to(self._root.resolve()).as_posix(),
            "filename": raw_file.name,
            "mission": mission,
            "provider": provider,
            "provider_path": provider_path,
            "version": data_version,
            "download_url": download_url,
            "acquired_at": acquired_at or _utc_now_iso(),
            "checksum": _sha256_file(raw_file),
            "size_bytes": raw_file.stat().st_size,
        }
        _write_json(manifest_path, manifest)
        return RawFileRecord(path=raw_file, manifest_path=manifest_path)

    def import_raw_file(
        self,
        source: Path | str,
        *,
        mission: str,
        provider: str,
        provider_path: str,
        data_version: str | None = None,
        download_url: str | None = None,
        overwrite: bool = False,
    ) -> RawFileRecord:
        """Copy a file obtained outside SOPRAN into ``raw/<mission>/<provider>/<provider_path>``.

        Use it for files acquired by hand (a request form, a collaborator, a portal
        without plain HTTPS links). ``provider_path`` is the file's path at its
        provider, as for downloaded files. The copy is written to a temporary file
        and then put in place, and its manifest records the checksum; ``source`` is
        left untouched and its location is not recorded. An identical file already
        in place is only registered; a different one raises ``FileExistsError``
        unless ``overwrite=True``.
        """

        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(f"File to import not found: {source_path}")
        target = self.raw_path(*_raw_relative_parts(mission, provider, provider_path))
        relative = target.relative_to(self.raw_path())
        if target.exists() and target.resolve() == source_path.resolve():
            return self.register_raw_file(
                relative,
                mission=mission,
                provider=provider,
                provider_path=provider_path,
                data_version=data_version,
                download_url=download_url,
            )
        if target.is_file() and not overwrite:
            if _sha256_file(target) != _sha256_file(source_path):
                raise FileExistsError(
                    f"A different file is already stored at {target}; "
                    "pass overwrite=True to replace it."
                )
            if target.with_name(target.name + SHARD_SIDECAR_SUFFIX).is_file():
                return self.raw_file(relative)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary: Path | None = None
            try:
                with NamedTemporaryFile(
                    dir=target.parent, suffix=TEMP_MARKER, delete=False
                ) as out, source_path.open("rb") as stream:
                    temporary = Path(out.name)
                    copyfileobj(stream, out)
                # The old manifest describes the old content.
                target.with_name(target.name + SHARD_SIDECAR_SUFFIX).unlink(missing_ok=True)
                temporary.replace(target)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return self.register_raw_file(
            relative,
            mission=mission,
            provider=provider,
            provider_path=provider_path,
            data_version=data_version,
            download_url=download_url,
        )

    def rebuild_raw_file_registry(self) -> Any:
        path = self.registry_path("raw_files.parquet")
        manifests = _raw_manifest_paths(self._root)
        frame = _raw_file_index_frame(_raw_file_index_rows(self._root))
        _write_registry(frame, path, _files_signature(manifests, self._root))
        return frame.sort("path")

    def raw_files(
        self,
        *,
        mission: str | None = None,
        provider: str | None = None,
        filename: str | None = None,
        provider_path: str | None = None,
        data_version: str | None = None,
        acquired_after: str | None = None,
        acquired_before: str | None = None,
        refresh: bool = False,
    ) -> Any:
        import polars as pl

        index_path = self.registry_path("raw_files.parquet")
        # The registry is a machine-local index; rebuild it whenever manifests change.
        signature = _files_signature(_raw_manifest_paths(self._root), self._root)
        if refresh or not _registry_current(index_path, signature):
            frame = self.rebuild_raw_file_registry()
        else:
            frame = pl.read_parquet(index_path)

        filters = {
            "mission": mission,
            "provider": provider,
            "filename": filename,
            "provider_path": provider_path,
            "version": data_version,
        }
        for column, value in filters.items():
            if value is not None:
                frame = frame.filter(pl.col(column) == value)
        if acquired_after is not None or acquired_before is not None:
            frame = frame.filter(pl.col("acquired_at") != "")
        if acquired_after is not None:
            frame = frame.filter(pl.col("acquired_at") >= acquired_after)
        if acquired_before is not None:
            frame = frame.filter(pl.col("acquired_at") < acquired_before)
        return frame.sort("path")

    def database(self, name: str, *, create: bool = False) -> Any:
        from sopran.core.database import Database

        if not name:
            raise ValueError("database name must not be empty")
        database = Database(name=name, root=self.database_path(name), store=self)
        if create:
            database.create()
        return database

    def event_catalog(self, name: str, *, create: bool = False) -> Any:
        from sopran.core.events import EventCatalog

        if not name:
            raise ValueError("event catalog name must not be empty")
        catalog = EventCatalog(name=name, root=self.database_path(name), store=self)
        if create:
            catalog.create()
        return catalog

    def dataset_path(
        self,
        dataset_id: str,
        *,
        layer: str,
        variant_id: str | None = None,
    ) -> Path:
        parts = _dataset_parts(dataset_id)
        if variant_id is not None:
            _validate_variant_id(variant_id)
            parts = (*parts, "variants", variant_id)
        return self._layer_path(layer, *parts)

    def dataset(
        self,
        dataset_id: str,
        *,
        layer: str | None = None,
        variant_id: str | None = None,
    ) -> DatasetRecord:
        if layer is not None:
            record = DatasetRecord(
                root=self.dataset_path(
                    dataset_id,
                    layer=layer,
                    variant_id=variant_id,
                )
            )
            if record.manifest_path.exists():
                return record
            suffix = f", variant={variant_id}" if variant_id is not None else ""
            raise DatasetNotFoundError(f"Dataset not found: {dataset_id} ({layer}{suffix})")

        matches = []
        for candidate_layer in _LAYERS:
            record = DatasetRecord(
                root=self.dataset_path(
                    dataset_id,
                    layer=candidate_layer,
                    variant_id=variant_id,
                )
            )
            if record.manifest_path.exists():
                matches.append(record)
        if len(matches) == 1:
            return matches[0]
        if not matches:
            suffix = f" (variant={variant_id})" if variant_id is not None else ""
            raise DatasetNotFoundError(f"Dataset not found: {dataset_id}{suffix}")
        raise DatasetNotFoundError(f"Dataset exists in multiple layers: {dataset_id}")

    def register_dataset(
        self,
        *,
        dataset_id: str,
        layer: str,
        variant_id: str | None = None,
        variant: dict[str, Any] | None = None,
        mission: str,
        instrument: str,
        product: str,
        schema: InstrumentSchema,
        time_coverage: TimeRange | None,
        source_files: tuple[str, ...] = (),
        source_datasets: tuple[str, ...] = (),
        shards: tuple[dict[str, Any], ...] = (),
        producer: str = "sopran",
        provenance: dict[str, Any] | None = None,
        status: str = "candidate",
        parameters: dict[str, Any] | None = None,
        context: Any | None = None,
        storage_layout: dict[str, Any] | None = None,
        dataset_version: str = "1",
        partitioning: tuple[str, ...] = (),
        managed: bool = False,
        _prune_shard_sidecars: bool = True,
        _external_source_files: tuple[dict[str, Any], ...] = (),
    ) -> DatasetRecord:
        """Write manifest, schema and catalog; ``shards`` is the complete shard list.

        ``managed=True`` marks datasets that sopran creates and reuses on its own
        (caches and pipeline products with content-derived variants); they are
        synchronized by default. Shard sidecars not in ``shards`` are removed.
        ``source_files`` inside the Store are recorded root-relative; files outside
        it go to ``external_source_files`` as name, sha256 and size, without a path.
        """
        _validate_dataset_status(status)
        source_files, external_source_files = split_store_source_files(self._root, source_files)
        external_source_files = _unique_references(
            (*_external_source_files, *external_source_files)
        )
        record = DatasetRecord(
            root=self.dataset_path(
                dataset_id,
                layer=layer,
                variant_id=variant_id,
            )
        )
        record.root.mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {
            "dataset_id": dataset_id,
            "layer": layer,
            "mission": mission,
            "instrument": instrument,
            "product": product,
            "version": dataset_version,
            "schema_version": _DATASET_SCHEMA_VERSION,
            "status": status,
            "created_at": _utc_now_iso(),
            "time_coverage": _time_coverage_to_json(time_coverage),
            "source_datasets": list(source_datasets),
            "source_files": list(source_files),
            "producer": producer,
            "software": _software_metadata(),
            "parameters": parameters or {},
            "partitioning": list(partitioning),
            "managed": bool(managed),
        }
        if external_source_files:
            manifest["external_source_files"] = [dict(item) for item in external_source_files]
        if storage_layout is not None:
            manifest["storage_layout"] = storage_layout
        if variant_id is not None:
            manifest["variant"] = {**(variant or {}), "id": variant_id}
        if provenance is not None:
            manifest["provenance"] = provenance
        if context is not None:
            manifest["context"] = _context_metadata(context)
        _write_dataset_metadata(
            record,
            manifest=manifest,
            schema_payload=_schema_to_json(schema),
            shards=shards,
            prune_sidecars=_prune_shard_sidecars,
        )
        return record

    def write_parquet_dataset(
        self,
        *,
        dataset_id: str,
        layer: str,
        variant_id: str | None = None,
        variant: dict[str, Any] | None = None,
        mission: str,
        instrument: str,
        product: str,
        schema: InstrumentSchema,
        time_coverage: TimeRange,
        frame: Any,
        source_files: tuple[str, ...] = (),
        source_datasets: tuple[str, ...] = (),
        shard_path: str = "shards/part-000.parquet",
        compression: str = "zstd",
        overwrite: bool = False,
        append: bool = False,
        producer: str = "sopran",
        provenance: dict[str, Any] | None = None,
        parameters: dict[str, Any] | None = None,
        context: Any | None = None,
        status: str = "candidate",
        dataset_version: str = "1",
        partitioning: tuple[str, ...] = (),
        managed: bool = False,
    ) -> DatasetRecord:
        """Write one shard; ``append`` keeps the other shards (catalog and sidecars).

        Appends never delete other shards' sidecars, so concurrent writers of the
        same dataset lose at most catalog rows, which ``rebuild_catalog`` restores.
        """
        if append and overwrite:
            raise ValueError("append and overwrite cannot both be true")
        _validate_dataset_status(status)
        _validate_product_frame(frame, schema, product)

        record = DatasetRecord(
            root=self.dataset_path(
                dataset_id,
                layer=layer,
                variant_id=variant_id,
            )
        )
        existing_shards = _merged_shards(record) if append else ()
        manifest_time_coverage = (
            _merge_time_coverage(record.manifest_path, time_coverage) if append else time_coverage
        )
        manifest_source_files = (
            _merge_source_files(record.manifest_path, source_files) if append else source_files
        )
        manifest_external_source_files = (
            _manifest_external_source_files(record.manifest_path) if append else ()
        )
        manifest_source_datasets = (
            _merge_source_datasets(record.manifest_path, source_datasets)
            if append
            else source_datasets
        )
        if append and shard_path == "shards/part-000.parquet":
            shard_path = _next_shard_path(existing_shards)
        target = _resolve_child(record.root, shard_path)
        if target.exists() and not overwrite:
            raise FileExistsError(f"Parquet shard already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target_preexisting = target.exists()
        temp_target = target.with_name(f"{target.name}{TEMP_MARKER}")
        backup_target = _sibling_temp_path(target, BACKUP_MARKER)
        if temp_target.exists():
            temp_target.unlink()
        new_target_written = False
        try:
            frame.write_parquet(temp_target, compression=compression)
            if target_preexisting:
                target.replace(backup_target)
            temp_target.replace(target)
            new_target_written = True
            written = self.register_dataset(
                dataset_id=dataset_id,
                layer=layer,
                variant_id=variant_id,
                variant=variant,
                mission=mission,
                instrument=instrument,
                product=product,
                schema=schema,
                time_coverage=manifest_time_coverage,
                source_files=manifest_source_files,
                source_datasets=manifest_source_datasets,
                shards=(
                    *existing_shards,
                    {
                        "path": Path(shard_path).as_posix(),
                        "start": time_coverage.start_iso,
                        "stop": time_coverage.stop_iso,
                        "row_count": _frame_row_count(frame),
                        "checksum": _sha256_file(target),
                        "status": "complete",
                    },
                ),
                producer=producer,
                provenance=provenance,
                parameters=parameters,
                context=context,
                storage_layout=_parquet_storage_layout(frame, schema, product),
                status=status,
                dataset_version=dataset_version,
                partitioning=partitioning,
                managed=managed,
                _prune_shard_sidecars=not append,
                _external_source_files=manifest_external_source_files,
            )
        except Exception:
            if new_target_written and target.exists():
                target.unlink()
            if target_preexisting and backup_target.exists():
                backup_target.replace(target)
            if temp_target.exists():
                temp_target.unlink()
            if backup_target.exists():
                backup_target.unlink()
            raise
        if backup_target.exists():
            backup_target.unlink()
        return written

    def scan_dataset(
        self,
        dataset_id: str,
        *,
        layer: str,
        variant_id: str | None = None,
    ) -> Any:
        record = DatasetRecord(
            root=self.dataset_path(
                dataset_id,
                layer=layer,
                variant_id=variant_id,
            )
        )
        if not record.catalog_path.exists():
            suffix = f", variant={variant_id}" if variant_id is not None else ""
            raise DatasetNotFoundError(f"Dataset not found: {dataset_id} ({layer}{suffix})")
        return record.scan(dataset_id=dataset_id)

    def dataset_source_files(
        self,
        dataset_id: str,
        *,
        layer: str | None = None,
        variant_id: str | None = None,
    ) -> tuple[RawFileRecord, ...]:
        """Raw-file records of the dataset's Store sources.

        External sources (``external_source_files``, and absolute paths outside the
        Store written by earlier versions) are identity records, not Store files,
        and are not returned.
        """
        manifest = self.dataset(
            dataset_id,
            layer=layer,
            variant_id=variant_id,
        ).manifest()
        resolved_root = self._root.resolve()
        return tuple(
            self.raw_file(source)
            for source in map(str, manifest.get("source_files", []))
            if not _is_external_source(resolved_root, source)
        )

    def verify_dataset(
        self,
        dataset_id: str,
        *,
        layer: str | None = None,
        variant_id: str | None = None,
        source_files: bool = True,
        shard_status: str | None = None,
    ) -> bool:
        record = self.dataset(dataset_id, layer=layer, variant_id=variant_id)
        if not record.verify_checksums(status=shard_status):
            return False
        if source_files:
            try:
                source_records = self.dataset_source_files(
                    dataset_id,
                    layer=layer,
                    variant_id=variant_id,
                )
            except (FileNotFoundError, ValueError):
                # Missing raw files and malformed source entries both fail the audit.
                return False
            return all(raw_file.verify_checksum() for raw_file in source_records)
        return True

    def rebuild_registry(self) -> Any:
        path = self.registry_path("datasets.parquet")
        manifests = _dataset_manifest_paths(self._root)
        frame = _dataset_index_frame(_dataset_index_rows(self._root))
        _write_registry(frame, path, _files_signature(manifests, self._root))
        return frame.sort(["layer", "dataset_id"])

    def dataset_records(self, *, layer: str | None = None) -> tuple[DatasetRecord, ...]:
        """Every dataset (manifest) in the Store, optionally of one layer."""
        layers = _LAYERS if layer is None else (layer,)
        paths = [
            p
            for p in _dataset_manifest_paths(self._root)
            if p.relative_to(self._root).parts[0] in layers
        ]
        return tuple(DatasetRecord(root=path.parent) for path in sorted(paths))

    def rebuild(self, *, layer: str | None = None) -> dict[str, Any]:
        """Rebuild every dataset catalog from shard sidecars, then the registries.

        Run after copying datasets between machines (e.g. with ``rsync``).
        """
        datasets = {}
        for record in self.dataset_records(layer=layer):
            datasets[record.root.relative_to(self._root).as_posix()] = record.rebuild_catalog()
        self.rebuild_registry()
        self.rebuild_raw_file_registry()
        return datasets

    def file_reference(self, path: Path | str) -> dict[str, Any]:
        """Portable reference to a file: Store-relative path when inside the Store,
        otherwise only an external hint; identity is the content checksum."""
        target = Path(path)
        reference = file_content_reference(target)
        try:
            reference["store_path"] = target.resolve().relative_to(self._root.resolve()).as_posix()
        except ValueError:
            reference["external_path"] = target.as_posix()
        return reference

    def datasets(
        self,
        *,
        layer: str | None = None,
        mission: str | None = None,
        instrument: str | None = None,
        product: str | None = None,
        variant_id: str | None = None,
        schema_version: str | None = None,
        dataset_version: str | None = None,
        status: str | None = None,
        time_range: TimeRange | None = None,
        created_after: str | None = None,
        created_before: str | None = None,
        refresh: bool = False,
    ) -> Any:
        import polars as pl

        index_path = self.registry_path("datasets.parquet")
        # The registry is a machine-local index; rebuild it whenever manifests change.
        signature = _files_signature(_dataset_manifest_paths(self._root), self._root)
        if refresh or not _registry_current(index_path, signature):
            frame = self.rebuild_registry()
        else:
            frame = pl.read_parquet(index_path)

        filters = {
            "layer": layer,
            "mission": mission,
            "instrument": instrument,
            "product": product,
            "variant_id": variant_id,
            "schema_version": schema_version,
            "version": dataset_version,
            "status": status,
        }
        for column, value in filters.items():
            if value is not None:
                frame = frame.filter(pl.col(column) == value)
        if time_range is not None:
            rows = [
                row
                for row in frame.to_dicts()
                if _time_coverage_intersects(
                    str(row.get("start") or ""),
                    str(row.get("stop") or ""),
                    time_range,
                )
            ]
            frame = pl.DataFrame(rows, schema=frame.schema)
        if created_after is not None or created_before is not None:
            frame = frame.filter(pl.col("created_at") != "")
        if created_after is not None:
            frame = frame.filter(pl.col("created_at") >= created_after)
        if created_before is not None:
            frame = frame.filter(pl.col("created_at") < created_before)
        return frame.sort(["layer", "dataset_id"])

    def _layer_path(self, layer: str, *parts: str) -> Path:
        if layer == "raw":
            return self.raw_path(*parts)
        if layer == "normalized":
            return self.normalized_path(*parts)
        if layer == "features":
            return self.features_path(*parts)
        if layer == "models":
            return self.models_path(*parts)
        if layer == "databases":
            return self.database_path(*parts)
        raise ValueError("layer must be raw, normalized, features, models, or databases")


@dataclass(frozen=True)
class DatasetRecord:
    root: Path

    @property
    def manifest_path(self) -> Path:
        return self.root / "dataset.json"

    @property
    def schema_path(self) -> Path:
        return self.root / "schema.json"

    @property
    def catalog_path(self) -> Path:
        return self.root / "catalog.parquet"

    def manifest(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(self.manifest_path.read_text(encoding="utf-8")))

    def schema(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(self.schema_path.read_text(encoding="utf-8")))

    def catalog(self) -> Any:
        import polars as pl

        return pl.read_parquet(self.catalog_path)

    def shards(self, *, status: str | None = None) -> tuple[dict[str, Any], ...]:
        if status is not None:
            _validate_catalog_shard_status(status)
        shards = _read_catalog_shards(self.catalog_path)
        if status is None:
            return shards
        return tuple(shard for shard in shards if shard.get("status") == status)

    def failed_shards(self) -> tuple[dict[str, Any], ...]:
        return self.shards(status="failed")

    def files(self) -> list[Path]:
        """Files of this dataset, excluding nested datasets, ``work/`` and temporaries."""
        return _owned_files(self.root)

    def replace_shard(
        self,
        shard_path: str | Path,
        *,
        frame: Any,
        time_coverage: TimeRange,
        compression: str = "zstd",
    ) -> DatasetRecord:
        path_text = Path(shard_path).as_posix()
        shards = [dict(shard) for shard in _merged_shards(self)]
        if path_text not in {shard["path"] for shard in shards}:
            raise KeyError(f"Shard not found in catalog: {path_text}")

        target = _resolve_child(self.root, path_text)
        target.parent.mkdir(parents=True, exist_ok=True)
        backup_target = _sibling_temp_path(target, BACKUP_MARKER)
        temp_target = _sibling_temp_path(target, TEMP_MARKER)
        try:
            frame.write_parquet(temp_target, compression=compression)
            if target.exists():
                target.replace(backup_target)
            temp_target.replace(target)
            for shard in shards:
                if shard["path"] == path_text:
                    shard.update(
                        start=time_coverage.start_iso,
                        stop=time_coverage.stop_iso,
                        row_count=_frame_row_count(frame),
                        checksum=_sha256_file(target),
                        status="complete",
                    )
            updated_shards = tuple(shards)
            manifest = self.manifest()
            manifest["time_coverage"] = _time_coverage_to_json(
                _time_coverage_from_shards(updated_shards)
            )
            _write_dataset_metadata(
                self,
                manifest=manifest,
                schema_payload=self.schema(),
                shards=updated_shards,
                prune_sidecars=False,
            )
        except Exception:
            if target.exists():
                target.unlink()
            if backup_target.exists():
                backup_target.replace(target)
            if temp_target.exists():
                temp_target.unlink()
            raise
        if backup_target.exists():
            backup_target.unlink(missing_ok=True)
        return self

    def scan(self, *, dataset_id: str | None = None) -> Any:
        import polars as pl

        paths = [
            _resolve_child(self.root, str(shard["path"]))
            for shard in self.shards(status="complete")
            if shard.get("path")
        ]
        if not paths:
            name = dataset_id or str(self.root)
            raise DatasetNotFoundError(f"Dataset has no complete parquet shards: {name}")
        return pl.scan_parquet([str(path) for path in paths])

    def verify_checksums(self, *, status: str | None = None) -> bool:
        for row in self.shards(status=status):
            shard_path = str(row.get("path") or "")
            expected = str(row.get("checksum") or "")
            if not shard_path:
                continue
            target = _resolve_child(self.root, shard_path)
            if not target.exists() or expected != _sha256_file(target):
                return False
        return True

    def verify_shards(self) -> dict[str, list[str]]:
        """Compare complete shards of catalog and sidecars with the files on disk.

        Returns lists of shard paths that are ``missing``, have a different
        ``checksum``, or are known only to the catalog or only to sidecars (rerun
        ``rebuild_catalog`` for the latter two, e.g. after a sync).
        """
        catalog = {shard["path"]: shard for shard in _read_catalog_shards(self.catalog_path)}
        sidecars = {shard["path"]: shard for shard in _read_shard_sidecars(self.root)}
        report: dict[str, list[str]] = {
            "missing": [],
            "checksum": [],
            "catalog_only": sorted(set(catalog) - set(sidecars)),
            "sidecar_only": sorted(set(sidecars) - set(catalog)),
        }
        for path, shard in sorted({**catalog, **sidecars}.items()):
            if shard.get("status") != "complete":
                continue
            target = _resolve_child(self.root, path)
            if not target.exists():
                report["missing"].append(path)
            elif shard.get("checksum") != _sha256_file(target):
                report["checksum"].append(path)
        return report

    def rebuild_catalog(self) -> dict[str, int]:
        """Rebuild ``catalog.parquet`` from shard sidecars merged with the catalog.

        Sidecars win over catalog rows for the same path; catalog-only rows are
        kept and receive sidecars, so datasets written before sidecars existed are
        migrated. Use after copying shards from another machine or job.
        """
        catalog = _read_catalog_shards(self.catalog_path)
        sidecars = _read_shard_sidecars(self.root)
        shards = _merged_shards(self)
        manifest = self.manifest()
        coverage = _time_coverage_from_shards(shards)
        if coverage is not None:
            manifest["time_coverage"] = _time_coverage_to_json(coverage)
        _write_dataset_metadata(
            self,
            manifest=manifest,
            schema_payload=self.schema(),
            shards=shards,
            prune_sidecars=False,
        )
        return {
            "shards": len(shards),
            "catalog_rows": len(catalog),
            "sidecars": len(sidecars),
            "added_from_sidecars": len({s["path"] for s in shards} - {s["path"] for s in catalog}),
        }

    def update_shard_status(self, shard_path: str | Path, status: str) -> DatasetRecord:
        _validate_catalog_shard_status(status)
        path_text = Path(shard_path).as_posix()
        shards = [dict(shard) for shard in _merged_shards(self)]
        if path_text not in {shard["path"] for shard in shards}:
            raise KeyError(f"Shard not found in catalog: {path_text}")
        for shard in shards:
            if shard["path"] == path_text:
                shard["status"] = status
        _write_dataset_metadata(
            self,
            manifest=self.manifest(),
            schema_payload=self.schema(),
            shards=tuple(shards),
            prune_sidecars=False,
        )
        return self


def remove_shard_files(path: Path) -> None:
    """Delete a shard file and its sidecar (for shards dropped from a dataset)."""
    path.unlink(missing_ok=True)
    path.with_name(path.name + SHARD_SIDECAR_SUFFIX).unlink(missing_ok=True)


@dataclass(frozen=True)
class RawFileRecord:
    path: Path
    manifest_path: Path

    def manifest(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(self.manifest_path.read_text(encoding="utf-8")))

    def verify_checksum(self) -> bool:
        return self.manifest().get("checksum") == _sha256_file(self.path)


def _raw_relative_parts(mission: str, provider: str, provider_path: str) -> tuple[str, ...]:
    """Path components below ``raw/`` of ``<mission>/<provider>/<provider_path>``."""

    for name, value in (("mission", mission), ("provider", provider)):
        if (
            not value
            or value != value.strip()
            or any(char in value for char in '/\\:*?"<>|')
            or value in (".", "..")
        ):
            raise ValueError(f"{name} must be one portable path component: {value!r}")
    parts = PurePosixPath(provider_path)
    if (
        not parts.parts
        or parts.is_absolute()
        or ".." in parts.parts
        or ":" in provider_path
        or "\\" in provider_path
    ):
        raise ValueError(f"provider_path must be provider-relative: {provider_path!r}")
    return mission, provider, *parts.parts


def _dataset_parts(dataset_id: str) -> tuple[str, ...]:
    return tuple(part for part in dataset_id.split(".") if part)


def _validate_variant_id(variant_id: str) -> None:
    if not variant_id:
        raise ValueError("variant_id must not be empty")
    invalid = [
        character
        for character in variant_id
        if not (character.isalnum() or character in {"-", "_", "."})
    ]
    if invalid:
        raise ValueError("variant_id may only contain letters, numbers, '-', '_', or '.'")


def _schema_to_json(schema: InstrumentSchema) -> dict[str, Any]:
    return schema.to_metadata(schema_version=_DATASET_SCHEMA_VERSION)


def _validate_product_frame(frame: Any, schema: InstrumentSchema, product: str) -> None:
    try:
        schema.variable(product)
    except KeyError:
        return
    validate_schema(frame, schema, variables=(product,))


def _parquet_storage_layout(
    frame: Any,
    schema: InstrumentSchema,
    product: str,
) -> dict[str, Any]:
    columns = _frame_columns(frame)
    try:
        variable = schema.variable(product)
    except KeyError:
        return {
            "format": "parquet",
            "layout": "table",
            "index_columns": [],
            "value_columns": columns,
            "encoded_dims": [],
        }
    value_name = _variable_column_name(columns, variable)
    index_columns = [dim for dim in variable.dims if dim in columns]
    encoded_dims = [dim for dim in variable.dims if dim not in index_columns]
    value_columns = [value_name] if value_name is not None else [
        column for column in columns if column not in index_columns
    ]
    if not encoded_dims and value_name is not None:
        layout = "long"
    elif value_name is not None and _column_stores_array(frame, value_name):
        layout = "array"
    else:
        layout = "table"
    return {
        "format": "parquet",
        "layout": layout,
        "index_columns": index_columns,
        "value_columns": value_columns,
        "encoded_dims": encoded_dims,
    }


def _variable_column_name(columns: list[str], variable: VariableSchema) -> str | None:
    if variable.name in columns:
        return variable.name
    for alias in variable.aliases:
        if alias in columns:
            return alias
    return None


def _frame_columns(frame: Any) -> list[str]:
    if hasattr(frame, "collect_schema"):
        return [str(name) for name in frame.collect_schema().names()]
    if hasattr(frame, "columns"):
        return [str(column) for column in frame.columns]
    if isinstance(frame, Mapping):
        return [str(column) for column in frame]
    return []


def _column_stores_array(frame: Any, column: str) -> bool:
    dtype = _frame_column_dtype(frame, column)
    dtype_text = str(dtype).lower() if dtype is not None else ""
    if "array" in dtype_text or "list" in dtype_text:
        return True
    try:
        series = frame[column]
    except Exception:
        return False
    try:
        value = series[0]
    except Exception:
        return False
    return (
        isinstance(value, (list, tuple))
        or (
            hasattr(value, "shape")
            and not isinstance(value, (str, bytes, bytearray))
        )
    )


def _frame_column_dtype(frame: Any, column: str) -> Any | None:
    if hasattr(frame, "collect_schema"):
        return frame.collect_schema().get(column)
    if hasattr(frame, "schema") and isinstance(frame.schema, Mapping):
        return frame.schema.get(column)
    return None


def _software_metadata() -> dict[str, str]:
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "sopran": _sopran_version(),
    }


def _context_metadata(context: Any) -> dict[str, Any]:
    if isinstance(context, Mapping):
        return dict(context)
    metadata = getattr(context, "metadata", None)
    if callable(metadata):
        metadata = metadata()
    if isinstance(metadata, Mapping):
        return dict(metadata)
    to_metadata = getattr(context, "to_metadata", None)
    if callable(to_metadata):
        metadata = to_metadata()
    if isinstance(metadata, Mapping):
        return dict(metadata)
    raise TypeError("context must be a metadata mapping or expose metadata")


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _validate_dataset_status(status: str) -> None:
    if status not in _DATASET_STATUSES:
        allowed = ", ".join(_DATASET_STATUSES)
        raise ValueError(f"status must be one of: {allowed}")


def _validate_catalog_shard_status(status: str) -> None:
    if status not in _CATALOG_SHARD_STATUSES:
        allowed = ", ".join(_CATALOG_SHARD_STATUSES)
        raise ValueError(f"shard status must be one of: {allowed}")


def _sopran_version() -> str:
    try:
        return version("sopran")
    except PackageNotFoundError:
        return "0.0.0"


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    _write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _sibling_temp_path(path, TEMP_MARKER)
    try:
        temp_path.write_text(text, encoding="utf-8")
        temp_path.replace(path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def _write_parquet(frame: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _sibling_temp_path(path, TEMP_MARKER)
    try:
        frame.write_parquet(temp_path)
        temp_path.replace(path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def _write_dataset_metadata(
    record: DatasetRecord,
    *,
    manifest: dict[str, Any],
    schema_payload: dict[str, Any],
    shards: tuple[dict[str, Any], ...],
    prune_sidecars: bool = True,
) -> None:
    temp_manifest = _sibling_temp_path(record.manifest_path, TEMP_MARKER)
    temp_schema = _sibling_temp_path(record.schema_path, TEMP_MARKER)
    temp_catalog = _sibling_temp_path(record.catalog_path, TEMP_MARKER)
    temp_paths = (temp_manifest, temp_schema, temp_catalog)
    backups: list[tuple[Path, Path]] = []
    committed: list[Path] = []
    try:
        _write_json(temp_manifest, manifest)
        _write_json(temp_schema, schema_payload)
        _write_catalog(temp_catalog, shards)
        for target, temp in (
            (record.schema_path, temp_schema),
            (record.catalog_path, temp_catalog),
            (record.manifest_path, temp_manifest),
        ):
            backup = _sibling_temp_path(target, BACKUP_MARKER)
            if target.exists():
                target.replace(backup)
                backups.append((target, backup))
            temp.replace(target)
            committed.append(target)
    except Exception:
        for target in reversed(committed):
            if target.exists():
                target.unlink()
        for target, backup in reversed(backups):
            if backup.exists():
                backup.replace(target)
        for path in temp_paths:
            if path.exists():
                path.unlink()
        raise
    for _, backup in backups:
        if backup.exists():
            with suppress(OSError):
                backup.unlink(missing_ok=True)
    _sync_shard_sidecars(record.root, shards, prune=prune_sidecars)


def _shard_row(shard: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "path": Path(str(shard.get("path") or "")).as_posix(),
        "schema_version": str(shard.get("schema_version") or _DATASET_SCHEMA_VERSION),
        "start": str(shard.get("start") or ""),
        "stop": str(shard.get("stop") or ""),
        "row_count": int(shard.get("row_count") or 0),
        "checksum": str(shard.get("checksum") or ""),
        "status": str(shard.get("status") or "pending"),
    }


def _sidecar_path(root: Path, shard_path: str) -> Path:
    return _resolve_child(root, shard_path + SHARD_SIDECAR_SUFFIX)


def _sync_shard_sidecars(root: Path, shards: tuple[dict[str, Any], ...], *, prune: bool) -> None:
    """Write changed sidecars; with ``prune`` delete sidecars of unlisted shards."""
    listed = set()
    for shard in shards:
        row = _shard_row(shard)
        if not row["path"]:
            continue
        listed.add(row["path"])
        target = _sidecar_path(root, row["path"])
        if target.exists():
            with suppress(OSError, ValueError):
                if json.loads(target.read_text(encoding="utf-8")) == row:
                    continue
        _write_json(target, row)
    if prune:
        for sidecar in _owned_sidecars(root):
            shard_path = sidecar.relative_to(root).as_posix()[: -len(SHARD_SIDECAR_SUFFIX)]
            if shard_path not in listed:
                sidecar.unlink(missing_ok=True)


def _owned_files(root: Path) -> list[Path]:
    """Files of one dataset: skips nested datasets, ``work/`` and temporary files."""
    files: list[Path] = []
    for directory, subdirectories, names in os.walk(root):
        current = Path(directory)
        subdirectories[:] = sorted(
            name
            for name in subdirectories
            if not (current / name / "dataset.json").exists()
            and not (current == root and name == DATASET_WORK_DIRECTORY)
            and not (current == root and name == "variants")
        )
        files.extend(
            current / name
            for name in sorted(names)
            if TEMP_MARKER not in name and BACKUP_MARKER not in name
        )
    return files


def _owned_sidecars(root: Path) -> list[Path]:
    return [path for path in _owned_files(root) if path.name.endswith(SHARD_SIDECAR_SUFFIX)]


def _read_shard_sidecars(root: Path) -> tuple[dict[str, Any], ...]:
    rows = []
    for sidecar in _owned_sidecars(root):
        with suppress(OSError, ValueError):
            row = _shard_row(json.loads(sidecar.read_text(encoding="utf-8")))
            expected = sidecar.relative_to(root).as_posix()[: -len(SHARD_SIDECAR_SUFFIX)]
            if row["path"] == expected:
                rows.append(row)
    return tuple(rows)


def _merged_shards(record: DatasetRecord) -> tuple[dict[str, Any], ...]:
    """Catalog rows updated by sidecars (sidecars win), ordered by start and path."""
    merged = {
        row["path"]: row for row in map(_shard_row, _read_catalog_shards(record.catalog_path))
    }
    merged.update({row["path"]: row for row in _read_shard_sidecars(record.root)})
    return tuple(sorted(merged.values(), key=lambda row: (row["start"], row["path"])))


def _files_signature(paths: list[Path], root: Path) -> str:
    digest = sha256()
    for path in sorted(paths):
        stat = path.stat()
        key = f"{path.relative_to(root).as_posix()}|{stat.st_mtime_ns}|{stat.st_size}\n"
        digest.update(key.encode())
    return digest.hexdigest()


def _dataset_manifest_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for layer in _LAYERS:
        layer_root = root / layer
        if layer_root.exists():
            paths.extend(layer_root.rglob("dataset.json"))
    return paths


def _registry_current(index_path: Path, signature: str) -> bool:
    signature_path = index_path.with_name(index_path.name + ".signature")
    return (
        index_path.exists()
        and signature_path.exists()
        and signature_path.read_text(encoding="utf-8").strip() == signature
    )


def _write_registry(frame: Any, index_path: Path, signature: str) -> None:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    _write_parquet(frame, index_path)
    _write_text(index_path.with_name(index_path.name + ".signature"), signature)


def _write_catalog(path: Path, shards: tuple[dict[str, Any], ...]) -> None:
    import polars as pl

    schema = {
        "path": pl.Utf8,
        "schema_version": pl.Utf8,
        "start": pl.Utf8,
        "stop": pl.Utf8,
        "row_count": pl.Int64,
        "checksum": pl.Utf8,
        "status": pl.Utf8,
    }
    rows = [
        {
            "path": shard.get("path", ""),
            "schema_version": shard.get("schema_version", _DATASET_SCHEMA_VERSION),
            "start": shard.get("start", ""),
            "stop": shard.get("stop", ""),
            "row_count": int(shard.get("row_count", 0)),
            "checksum": shard.get("checksum", ""),
            "status": shard.get("status", "pending"),
        }
        for shard in shards
    ]
    for row in rows:
        _validate_catalog_shard_status(str(row["status"]))
    if not rows:
        _write_parquet(pl.DataFrame(schema=schema), path)
        return
    _write_parquet(pl.DataFrame(rows, schema=schema), path)


def _time_coverage_to_json(time_coverage: TimeRange | None) -> dict[str, str] | None:
    if time_coverage is None:
        return None
    return {
        "start": time_coverage.start_iso,
        "stop": time_coverage.stop_iso,
    }


def _merge_time_coverage(path: Path, new: TimeRange | None) -> TimeRange | None:
    if new is None or not path.exists():
        return new
    existing = json.loads(path.read_text(encoding="utf-8")).get("time_coverage")
    if not existing:
        return new
    existing_range = _time_range_from_coverage(
        str(existing.get("start") or ""),
        str(existing.get("stop") or ""),
    )
    if existing_range is None:
        return new
    return TimeRange(
        min(existing_range.start, new.start),
        max(existing_range.stop, new.stop),
    )


def _time_range_from_coverage(start: str, stop: str) -> TimeRange | None:
    if not start or not stop:
        return None
    try:
        return period(start, stop)
    except (TypeError, ValueError):
        return None


def _time_coverage_intersects(start: str, stop: str, time_range: TimeRange) -> bool:
    coverage = _time_range_from_coverage(start, stop)
    if coverage is None:
        return False
    return coverage.start < time_range.stop and coverage.stop > time_range.start


def _time_coverage_from_shards(shards: tuple[dict[str, Any], ...]) -> TimeRange | None:
    ranges = [
        coverage
        for shard in shards
        if str(shard.get("status") or "") == "complete"
        for coverage in (
            _time_range_from_coverage(
                str(shard.get("start") or ""),
                str(shard.get("stop") or ""),
            ),
        )
        if coverage is not None
    ]
    if not ranges:
        return None
    return TimeRange(
        min(time_range.start for time_range in ranges),
        max(time_range.stop for time_range in ranges),
    )


def _merge_source_files(path: Path, new: tuple[str, ...]) -> tuple[str, ...]:
    if not path.exists():
        return new
    manifest = json.loads(path.read_text(encoding="utf-8"))
    merged = []
    for source in (*manifest.get("source_files", []), *new):
        if source not in merged:
            merged.append(str(source))
    return tuple(merged)


def _manifest_external_source_files(path: Path) -> tuple[dict[str, Any], ...]:
    if not path.exists():
        return ()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    return tuple(
        dict(item) for item in manifest.get("external_source_files", []) if isinstance(item, dict)
    )


def _merge_source_datasets(path: Path, new: tuple[str, ...]) -> tuple[str, ...]:
    if not path.exists():
        return new
    manifest = json.loads(path.read_text(encoding="utf-8"))
    merged = []
    for source in (*manifest.get("source_datasets", []), *new):
        if source not in merged:
            merged.append(str(source))
    return tuple(merged)


def _read_catalog_shards(path: Path) -> tuple[dict[str, Any], ...]:
    if not path.exists():
        return ()

    import polars as pl

    rows = []
    for row in pl.read_parquet(path).iter_rows(named=True):
        shard_path = str(row.get("path") or "")
        if not shard_path:
            continue
        rows.append(
            {
                "path": shard_path,
                "schema_version": str(
                    row.get("schema_version") or _DATASET_SCHEMA_VERSION
                ),
                "start": str(row.get("start") or ""),
                "stop": str(row.get("stop") or ""),
                "row_count": int(row.get("row_count") or 0),
                "checksum": str(row.get("checksum") or ""),
                "status": str(row.get("status") or "complete"),
            }
        )
    return tuple(rows)


def _next_shard_path(shards: tuple[dict[str, Any], ...]) -> str:
    existing = {str(shard.get("path") or "") for shard in shards}
    index = 0
    while True:
        candidate = f"shards/part-{index:03d}.parquet"
        if candidate not in existing:
            return candidate
        index += 1


def _resolve_child(root: Path, child: str) -> Path:
    target = (root / child).resolve()
    resolved_root = root.resolve()
    if not target.is_relative_to(resolved_root):
        raise ValueError(f"Path escapes dataset root: {child}")
    return target


def _sibling_temp_path(path: Path, suffix: str) -> Path:
    while True:
        candidate = path.with_name(f"{uuid4().hex[:12]}{suffix}")
        if not candidate.exists():
            return candidate


def _resolve_raw_file(root: Path, path: Path | str) -> Path:
    raw_root = (root / "raw").resolve()
    candidate = Path(path)
    if candidate.is_absolute():
        target = candidate.resolve()
    else:
        parts = candidate.parts
        if parts and parts[0] == "raw":
            target = (root / candidate).resolve()
        else:
            target = (raw_root / candidate).resolve()
    if not target.is_relative_to(raw_root):
        raise ValueError(f"Raw file path escapes raw root: {path}")
    return target


def _frame_row_count(frame: Any) -> int:
    height = getattr(frame, "height", None)
    if height is not None:
        return int(height)
    if isinstance(frame, Mapping):
        return len(frame)
    return int(len(frame))


def _dataset_index_rows(root: Path) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for layer in _LAYERS:
        layer_root = root / layer
        if not layer_root.exists():
            continue
        for manifest_path in sorted(layer_root.rglob("dataset.json")):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            time_coverage = manifest.get("time_coverage") or {}
            variant = manifest.get("variant") or {}
            dataset_root = manifest_path.parent
            rows.append(
                {
                    "dataset_id": str(manifest.get("dataset_id") or ""),
                    "layer": str(manifest.get("layer") or layer),
                    "mission": str(manifest.get("mission") or ""),
                    "instrument": str(manifest.get("instrument") or ""),
                    "product": str(manifest.get("product") or ""),
                    "variant_id": str(variant.get("id") or ""),
                    "version": str(manifest.get("version") or "1"),
                    "schema_version": str(
                        manifest.get("schema_version") or _DATASET_SCHEMA_VERSION
                    ),
                    "status": str(manifest.get("status") or ""),
                    "created_at": str(manifest.get("created_at") or ""),
                    "start": str(time_coverage.get("start") or ""),
                    "stop": str(time_coverage.get("stop") or ""),
                    "path": dataset_root.relative_to(root).as_posix(),
                    "managed": bool(manifest.get("managed", False)),
                }
            )
    return tuple(rows)


def _dataset_index_frame(rows: tuple[dict[str, Any], ...]) -> Any:
    import polars as pl

    schema = {
        "dataset_id": pl.Utf8,
        "layer": pl.Utf8,
        "mission": pl.Utf8,
        "instrument": pl.Utf8,
        "product": pl.Utf8,
        "variant_id": pl.Utf8,
        "version": pl.Utf8,
        "schema_version": pl.Utf8,
        "status": pl.Utf8,
        "created_at": pl.Utf8,
        "start": pl.Utf8,
        "stop": pl.Utf8,
        "path": pl.Utf8,
        "managed": pl.Boolean,
    }
    if not rows:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame(rows, schema=schema)


def _raw_manifest_paths(root: Path) -> list[Path]:
    raw_root = root / "raw"
    return list(raw_root.rglob("*.sopran.json")) if raw_root.exists() else []


def _raw_file_index_rows(root: Path) -> tuple[dict[str, Any], ...]:
    raw_root = root / "raw"
    if not raw_root.exists():
        return ()

    rows: list[dict[str, Any]] = []
    for manifest_path in sorted(raw_root.rglob("*.sopran.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rows.append(
            {
                "path": str(manifest.get("path") or ""),
                "filename": str(manifest.get("filename") or ""),
                "mission": str(manifest.get("mission") or ""),
                "provider": str(manifest.get("provider") or ""),
                "provider_path": str(manifest.get("provider_path") or ""),
                "version": str(manifest.get("version") or ""),
                "download_url": str(manifest.get("download_url") or ""),
                "acquired_at": str(manifest.get("acquired_at") or ""),
                "checksum": str(manifest.get("checksum") or ""),
                "size_bytes": int(manifest.get("size_bytes") or 0),
            }
        )
    return tuple(rows)


def _raw_file_index_frame(rows: tuple[dict[str, Any], ...]) -> Any:
    import polars as pl

    schema = {
        "path": pl.Utf8,
        "filename": pl.Utf8,
        "mission": pl.Utf8,
        "provider": pl.Utf8,
        "provider_path": pl.Utf8,
        "version": pl.Utf8,
        "download_url": pl.Utf8,
        "acquired_at": pl.Utf8,
        "checksum": pl.Utf8,
        "size_bytes": pl.Int64,
    }
    if not rows:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame(rows, schema=schema)
