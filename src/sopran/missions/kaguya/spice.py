"""SELENE SPICE kernels (frames, clock, orbit and attitude) for KAGUYA vector transforms.

The kernels come from the DARTS PDS3 volume ``sln-l-spice-6-v1.0`` and live at
``raw/kaguya/darts-pds3/sln-l-spice-6-v1.0/slnsp_1000/data/<kind>/<file>``. The
generic lunar kernels (leap seconds, Moon frames, DE421) come from
:func:`sopran.frames.moon_spice_kernels`.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError
from sopran.core.plan import PlannedFile
from sopran.core.store import Store
from sopran.core.time import TimeRange
from sopran.frames.kernels import moon_spice_kernel_plan, moon_spice_kernels
from sopran.missions.kaguya.archive import SELENE_SPICE_PREFIX, KaguyaArchive

#: Frames, spacecraft clock and reconstructed orbit of SELENE (whole mission).
SELENE_STATIC_SPICE_KERNELS: tuple[str, ...] = (
    f"{SELENE_SPICE_PREFIX}fk/SEL_V01.TF",
    f"{SELENE_SPICE_PREFIX}sclk/SEL_M_V01.TSC",
    f"{SELENE_SPICE_PREFIX}spk/SEL_M_071020_090610_SGMH_02.BSP",
)
# Monthly attitude CK files cover 2007-10 through 2009-06.
_CK_FIRST_MONTH = "200710"
_CK_LAST_MONTH = "200906"


def selene_spice_kernel_paths(time: TimeRange) -> tuple[str, ...]:
    """Provider paths of the SELENE kernels for ``time`` (static kernels and monthly CKs)."""

    return (*SELENE_STATIC_SPICE_KERNELS, *_selene_ck_paths(time))


def selene_spice_kernel_plan(store: Store, time: TimeRange) -> tuple[PlannedFile, ...]:
    """Plan entries of the generic lunar and SELENE kernels for ``time`` (local checks only)."""

    archive = KaguyaArchive(store)
    return (
        *moon_spice_kernel_plan(store),
        *(
            archive.planned(path, role="spice_kernel")
            for path in selene_spice_kernel_paths(time)
        ),
    )


def selene_spice_kernels(
    store: Store,
    time: TimeRange,
    *,
    download: DownloadMode | None = None,
) -> tuple[Path, ...]:
    """Local paths of the Moon and SELENE attitude kernels for ``time``.

    Missing kernels are retrieved per ``download`` (``None`` follows
    ``spn.config``); kernels that stay missing raise
    :class:`~sopran.core.errors.DatasetNotFoundError`. Pass the result to
    :class:`~sopran.frames.FrameContext` (``spice_kernels=``).
    """

    policy = resolve_download_mode(download)
    paths = list(moon_spice_kernels(store, download=policy))
    archive = KaguyaArchive(store)
    absent: list[str] = []
    for provider_path in selene_spice_kernel_paths(time):
        result = archive.resolve(provider_path, download=policy)
        if result.path is None:
            absent.append(f"{provider_path} ({result.reason})")
        else:
            paths.append(result.path)
    if absent:
        raise DatasetNotFoundError(
            "Missing SELENE SPICE kernels: "
            + ", ".join(absent)
            + ". Pass download='missing' to retrieve them."
        )
    return tuple(paths)


def _selene_ck_paths(time: TimeRange) -> tuple[str, ...]:
    final = (time.stop - timedelta(microseconds=1)).date()
    year, month = time.start.year, time.start.month
    paths: list[str] = []
    while (year, month) <= (final.year, final.month):
        stamp = f"{year:04d}{month:02d}"
        if not _CK_FIRST_MONTH <= stamp <= _CK_LAST_MONTH:
            raise ValueError("SELENE attitude CK coverage is limited to 2007-10 through 2009-06")
        paths.append(f"{SELENE_SPICE_PREFIX}ck/SEL_M_{stamp}_S_V03.BC")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return tuple(paths)


__all__ = [
    "SELENE_STATIC_SPICE_KERNELS",
    "selene_spice_kernel_paths",
    "selene_spice_kernel_plan",
    "selene_spice_kernels",
]
