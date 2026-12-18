"""THEMIS-A, D and E CDF files from NASA SPDF/CDAWeb.

THEMIS-A (``tha``), THEMIS-D (``thd``) and THEMIS-E (``the``) stay in Earth orbit,
while THEMIS-B and C fly as ARTEMIS (``spn.artemis``). Their daily files share the
SPDF layout ``themis/<probe>/<level>/<instrument>/<year>/`` and the CDF variable
names, so the readers and archive paths come from :mod:`sopran.missions.artemis.cdaweb`.
The Store keeps the files at ``raw/themis/nasa-spdf/themis/...``.
"""

from __future__ import annotations

from sopran.core.archive import ArchiveFiles
from sopran.core.store import Store
from sopran.missions.artemis.cdaweb import (
    ESA_MODES,
    SPDF_DATA_URL,
    EsaMode,
    artemis_dataset,
    artemis_directory,
    artemis_remote_dir,
    read_esa_variable,
    read_fgm_field,
    read_state_position,
)

#: Probe attribute -> SPDF spacecraft id.
PROBE_IDS = {"a": "tha", "d": "thd", "e": "the"}
#: The five THEMIS probes were launched on 2007-02-17; no daily file predates it.
#: Days after this with no file in the archive are reported as ``not_in_archive``.
LAUNCH_DATE = "2007-02-17"


def themis_files(store: Store, *, timeout_seconds: float = 120.0) -> ArchiveFiles:
    """THEMIS files of the SPDF archive, stored below ``raw/themis/nasa-spdf/``."""

    return ArchiveFiles(store, "themis", "nasa-spdf", SPDF_DATA_URL, timeout_seconds)


themis_directory = artemis_directory
themis_dataset = artemis_dataset
themis_remote_dir = artemis_remote_dir

__all__ = [
    "ESA_MODES",
    "LAUNCH_DATE",
    "PROBE_IDS",
    "SPDF_DATA_URL",
    "EsaMode",
    "read_esa_variable",
    "read_fgm_field",
    "read_state_position",
    "themis_dataset",
    "themis_directory",
    "themis_files",
    "themis_remote_dir",
]
