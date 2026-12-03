"""NAIF generic SPICE kernels for lunar frames, retrieved into the Store.

The kernels (leap seconds, the Moon's ME/PA frame definitions and orientation,
and the DE421 planetary ephemeris) live at
``raw/spice/naif-generic-kernels/generic_kernels/...`` with the same relative
paths as on the NAIF server.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError
from sopran.core.plan import PlannedFile
from sopran.core.raw_layout import RawLocation, register_raw_layout_rule
from sopran.core.store import Store

NAIF_BASE_URL = "https://naif.jpl.nasa.gov/pub/naif/"
NAIF_PROVIDER = "naif-generic-kernels"
#: Leap seconds, Moon frames (ME and PA), lunar orientation and the DE421 ephemeris.
MOON_SPICE_KERNELS: tuple[str, ...] = (
    "generic_kernels/lsk/naif0012.tls",
    "generic_kernels/fk/satellites/moon_080317.tf",
    "generic_kernels/fk/satellites/moon_assoc_me.tf",
    "generic_kernels/pck/pck00010.tpc",
    "generic_kernels/pck/moon_pa_de421_1900-2050.bpc",
    "generic_kernels/spk/planets/a_old_versions/de421.bsp",
)


def naif_files(store: Store) -> ArchiveFiles:
    return ArchiveFiles(store, "spice", NAIF_PROVIDER, NAIF_BASE_URL)


def moon_spice_kernel_plan(store: Store) -> tuple[PlannedFile, ...]:
    """Plan entries of the generic lunar kernels (local checks only)."""

    files = naif_files(store)
    return tuple(files.planned(path, role="spice_kernel") for path in MOON_SPICE_KERNELS)


def moon_spice_kernels(
    store: Store | None = None, *, download: DownloadMode | None = None
) -> tuple[Path, ...]:
    """Local paths of the generic lunar kernels, retrieving missing ones per ``download``.

    Pass the result to :class:`~sopran.frames.FrameContext` (``spice_kernels=``) to
    transform between SSE, GSE, MOON_ME and MOON_PA.
    """

    files = naif_files(store or Store())
    policy = resolve_download_mode(download)
    paths: list[Path] = []
    absent: list[str] = []
    for relative in MOON_SPICE_KERNELS:
        result = files.resolve(relative, download=policy)
        if result.path is None:
            absent.append(f"{relative} ({result.reason})")
        else:
            paths.append(result.path)
    if absent:
        raise DatasetNotFoundError(
            "Missing NAIF generic SPICE kernels: "
            + ", ".join(absent)
            + ". Pass download='missing' to retrieve them."
        )
    return tuple(paths)


_LEGACY_PREFIX = ("spice", "kernels", "generic_kernels")
_RENAMED = {
    "generic_kernels/spk/planets/de421.bsp": "generic_kernels/spk/planets/a_old_versions/de421.bsp"
}


def _legacy_generic_kernel(
    path: PurePosixPath, manifest: Mapping[str, Any] | None
) -> RawLocation | None:
    """``raw/spice/kernels/generic_kernels/...`` from earlier versions."""

    if path.parts[: len(_LEGACY_PREFIX)] != _LEGACY_PREFIX or len(path.parts) <= 3:
        return None
    provider_path = "/".join(("generic_kernels", *path.parts[3:]))
    provider_path = _RENAMED.get(provider_path, provider_path)
    return RawLocation(
        "spice",
        NAIF_PROVIDER,
        provider_path,
        download_url=(manifest or {}).get("download_url") or NAIF_BASE_URL + provider_path,
    )


register_raw_layout_rule("spice", _legacy_generic_kernel)

__all__ = [
    "MOON_SPICE_KERNELS",
    "NAIF_BASE_URL",
    "moon_spice_kernel_plan",
    "moon_spice_kernels",
    "naif_files",
]
