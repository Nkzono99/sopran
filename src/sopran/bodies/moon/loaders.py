"""Retrieval and reading of the distributed Moon surface files (DEM, SVM).

Each source file lives at ``raw/moon/<provider>/<provider_path>`` in the Store and
is retrieved through :class:`~sopran.core.archive.ArchiveFiles`. Files that earlier
versions stored at ``raw/moon/<product>/<filename>`` are moved there by
``sopran-store migrate-raw`` with the rule registered at the end of this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from sopran.core.archive import ArchiveFiles, FileResult
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError, DownloadError
from sopran.core.plan import PlannedFile
from sopran.core.raw_layout import RawLocation, register_raw_layout_rule
from sopran.core.store import Store
from sopran.maps.raster import RasterLayer

from .dem import load_dem_raster
from .models import SurfaceSource, plan_parameters
from .sources import SURFACE_SOURCE_INFO, canonical_source_id
from .svm import read_ravat2020_grid, read_tsunakawa_svm_npy, read_tsunakawa_svm_text
from .tiled import load_tiled_raster, require_region, tiled_source

if TYPE_CHECKING:
    from .api import SurfaceEndpoint


def surface_files(store: Store, source: SurfaceSource) -> ArchiveFiles:
    """Archive of ``source``'s provider, mirrored under ``raw/moon/<provider>/``."""

    return ArchiveFiles(store, "moon", source.provider, source.base_url)


def planned_surface_file(store: Store, source: SurfaceSource) -> PlannedFile:
    """Plan entry of a source file (local checks only)."""

    files = surface_files(store, source)
    if source.url is not None:
        return files.planned(source.provider_path, url=source.url)
    status = files.status(source.provider_path)
    return PlannedFile(
        provider_path=source.provider_path,
        status=status if status in ("local", "shared") else "manual",
        url=None,
        raw_path=files.raw_relative(source.provider_path),
        note=source.manual_note or f"manual acquisition from {source.landing_page}",
    )


def resolve_surface_file(
    store: Store, source: SurfaceSource, *, download: DownloadMode
) -> FileResult:
    """Local path of a source file, retrieving it per ``download``, or why it is absent.

    Sources without a download URL are never retrieved; when absent their reason is
    ``manual_acquisition``.
    """

    files = surface_files(store, source)
    if source.url is None:
        result = files.resolve(source.provider_path, download="never")
        if result.path is not None:
            return result
        return FileResult(source.provider_path, None, "manual_acquisition")
    return files.resolve(
        source.provider_path,
        download=download,
        url=source.url,
        sha256=source.sha256,
        data_version=source.version,
    )


def surface_data_path(
    *,
    endpoint: SurfaceEndpoint,
    source: str,
    path: Path | str | None,
    store: Store,
    download: DownloadMode,
) -> Path:
    """The file ``load()`` reads: ``path=`` when given, otherwise the Store copy."""

    if path is not None:
        return Path(path)
    info = endpoint.source_info(source)
    result = resolve_surface_file(store, info, download=download)
    if result.path is None:
        raise DatasetNotFoundError(missing_surface_message(endpoint, info, result))
    return result.path


def missing_surface_message(
    endpoint: SurfaceEndpoint, source: SurfaceSource, result: FileResult
) -> str:
    """Why a source file is absent and which call to try next."""

    label = f"moon.{endpoint.variable}"
    head = (
        f"{label} ({source.source_id}) has no data: {source.raw_path} is absent ({result.reason})."
    )
    if result.reason == "manual_acquisition":
        return (
            f"{head} {source.manual_note or 'The source needs manual acquisition.'} "
            f"See {label}.acquisition_guide()."
        )
    if result.reason == "not_in_archive":
        return (
            f"{head} The provider has no file at {result.url}. Check the source with "
            f"{label}.acquisition_guide(), or pass path=."
        )
    size = f" ({source.size})" if source.size else ""
    return (
        f"{head} Pass download='missing' to retrieve it{size}, call "
        f"{label}.download(), or pass path=."
    )


def download_surface_source(
    source: SurfaceSource,
    *,
    product: str,
    store: Store,
    overwrite: bool,
) -> Path:
    """Retrieve a source file into the Store and return its path."""

    if source.url is None:
        raise DownloadError(
            f"Moon.{product} source {source.source_id} requires manual acquisition "
            f"(manual_acquisition): {source.filename}. {source.manual_note or ''}".strip()
        )
    result = resolve_surface_file(store, source, download="always" if overwrite else "missing")
    if result.path is None:
        raise DownloadError(
            f"Moon.{product} source {source.source_id} is not at the provider "
            f"({result.reason}): {result.url}"
        )
    return result.path


def coerce_store(store: Store | str | Path | None) -> Store:
    if isinstance(store, Store):
        return store
    return Store(store)


def load_surface_raster(endpoint: SurfaceEndpoint, **parameters: Any) -> RasterLayer:
    """Read a DEM or SVM raster from ``path=`` or the Store."""

    store = coerce_store(parameters.pop("store", None))
    download = resolve_download_mode(parameters.pop("download", None))
    path = parameters.pop("path", parameters.pop("filepath", None))
    source = str(parameters.get("source", endpoint.default_source or ""))
    tiles = tiled_source(source)
    if tiles is not None:
        if path is not None:
            raise ValueError(
                f"{tiles.source_id} is read tile by tile from the Store; place the tiles under "
                f"raw/moon/{tiles.provider}/ or pass store= instead of path="
            )
        options = {
            key: parameters.pop(key)
            for key in ("stride", "max_pixels", "missing")
            if key in parameters
        }
        plan = endpoint.plan(store=store, download=download, **parameters, **options)
        return load_tiled_raster(
            tiles,
            region=require_region(tiles, plan.parameters.get("region")),
            store=store,
            download=download,
            variable=endpoint.variable,
            metadata=plan_parameters(plan),
            **options,
        )
    plan = endpoint.plan(store=store, download=download, path=path, **parameters)
    source = str(plan.parameters.get("source", endpoint.default_source or ""))
    data_path = surface_data_path(
        endpoint=endpoint, source=source, path=path, store=store, download=download
    )
    source_id = canonical_source_id(source)
    info = SURFACE_SOURCE_INFO.get(source_id)
    frame = str(parameters.get("frame") or (info.frame if info is not None else "Moon body-fixed"))
    metadata = plan_parameters(plan)
    if info is not None and info.frame_basis is not None:
        metadata["frame_basis"] = info.frame_basis
    if endpoint.product == "dem":
        return load_dem_raster(endpoint, plan, data_path, frame=frame, metadata=metadata)
    if endpoint.product == "svm":
        if source_id == "ravat2020.l1":
            return read_ravat2020_grid(
                data_path,
                component=str(plan.parameters.get("component", "total")),
                source=source_id,
                body=endpoint.body.name,
                frame=frame,
                metadata=metadata,
            )
        if data_path.suffix.lower() == ".npy":
            return read_tsunakawa_svm_npy(
                data_path,
                source=source_id,
                body=endpoint.body.name,
                frame=frame,
                metadata=metadata,
            )
        return read_tsunakawa_svm_text(
            data_path,
            source=source_id,
            body=endpoint.body.name,
            frame=frame,
            metadata=metadata,
        )
    raise NotImplementedError(f"Moon.{endpoint.product} is computed: use compute()")


# Earlier versions stored distributed surface files at raw/moon/<product>/<filename>
# and recorded the source id as provider_path in the manifest.
_LEGACY_PRODUCTS = frozenset({"dem", "svm"})


def _legacy_surface_file(
    path: PurePosixPath, manifest: Mapping[str, Any] | None
) -> RawLocation | None:
    """Canonical location of a file under ``raw/moon/<product>/`` from earlier versions."""

    if len(path.parts) != 3 or path.parts[0] != "moon" or path.parts[1] not in _LEGACY_PRODUCTS:
        return None
    product, filename = path.parts[1], path.parts[2]
    recorded = manifest or {}
    source = SURFACE_SOURCE_INFO.get(canonical_source_id(str(recorded.get("provider_path"))))
    if source is None or source.product != product:
        source = next(
            (
                info
                for info in SURFACE_SOURCE_INFO.values()
                if info.product == product and info.filename == filename
            ),
            None,
        )
    if source is None:
        return None
    return RawLocation(
        "moon",
        source.provider,
        source.provider_path,
        download_url=recorded.get("download_url") or source.url,
        data_version=recorded.get("version") or source.version,
    )


register_raw_layout_rule("moon", _legacy_surface_file)
