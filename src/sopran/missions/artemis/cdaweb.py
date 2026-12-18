"""ARTEMIS (THEMIS-B/C) CDF files from NASA SPDF/CDAWeb.

ARTEMIS P1 is THEMIS-B (``thb``) and P2 is THEMIS-C (``thc``). Daily files live in
the SPDF archive under ``themis/<probe>/<level>/<instrument>/<year>/`` with a version
suffix, so the newest version for a day is chosen from the directory listing. The
Store keeps them at ``raw/artemis/nasa-spdf/themis/...`` with that archive path as
``provider_path``; files written by earlier versions under ``raw/artemis/themis/``
move there with ``sopran-store migrate-raw``.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.cdf import cdf_raw, cdf_values, open_cdf
from sopran.core.errors import DecodeError
from sopran.core.raw_layout import prefix_rule, register_raw_layout_rule
from sopran.core.schema import INTEGRATION_COORD
from sopran.core.store import Store

if TYPE_CHECKING:
    import xarray as xr
    from cdflib import CDF

SPDF_DATA_URL = "https://spdf.gsfc.nasa.gov/pub/data/"
SPDF_THEMIS_URL = SPDF_DATA_URL + "themis/"
PROBE_IDS = {"p1": "thb", "p2": "thc"}
EsaMode = Literal["reduced", "full", "burst"]
ESA_MODES: dict[str, str] = {"reduced": "r", "full": "f", "burst": "b"}
#: First daily file of each probe and instrument in the SPDF archive (2007 directories).
COVERAGE_START: dict[tuple[str, str], str] = {
    ("thb", "fgm"): "2007-02-24",
    ("thb", "esa"): "2007-03-07",
    ("thb", "state"): "2007-02-17",
    ("thc", "fgm"): "2007-02-22",
    ("thc", "esa"): "2007-03-07",
    ("thc", "state"): "2007-02-17",
}

# Files of earlier versions: raw/artemis/themis/<probe>/... (no provider directory).
register_raw_layout_rule(
    "artemis",
    prefix_rule(
        "artemis/themis",
        mission="artemis",
        provider="nasa-spdf",
        provider_prefix="themis/",
        base_url=SPDF_DATA_URL,
    ),
)


def _level(instrument: str) -> str:
    return "l1" if instrument == "state" else "l2"


def artemis_files(store: Store, *, timeout_seconds: float = 120.0) -> ArchiveFiles:
    """ARTEMIS files of the SPDF archive, stored below ``raw/artemis/nasa-spdf/``."""

    return ArchiveFiles(store, "artemis", "nasa-spdf", SPDF_DATA_URL, timeout_seconds)


def artemis_directory(probe_id: str, instrument: str) -> str:
    """Archive directory below ``pub/data/``, such as ``themis/thb/l2/fgm``."""

    return f"themis/{probe_id}/{_level(instrument)}/{instrument}"


def artemis_dataset(probe_id: str, instrument: str) -> str:
    """File-name stem of the daily files, such as ``thb_l2_fgm``."""

    return f"{probe_id}_{_level(instrument)}_{instrument}"


def artemis_remote_dir(probe_id: str, instrument: str, year: int) -> str:
    return f"{SPDF_DATA_URL}{artemis_directory(probe_id, instrument)}/{year:04d}/"


def artemis_filename(probe_id: str, instrument: str, day: date, version: int) -> str:
    return f"{artemis_dataset(probe_id, instrument)}_{day:%Y%m%d}_v{version:02d}.cdf"


def read_fgm_field(
    path: Path | str,
    probe_id: str,
    *,
    frame: Literal["gse", "gsm"] = "gse",
    extra: str = "artemis",
) -> xr.DataArray:
    """Spin-resolution (~3 s) FGS magnetic field (all qualities) from one FGM Level 2 file.

    ``frame`` picks ``<probe>_fgs_gse`` (default) or ``<probe>_fgs_gsm``; ``extra``
    names the optional dependency group in the error raised when cdflib is missing.
    """

    if frame not in {"gse", "gsm"}:
        raise ValueError("frame must be 'gse' or 'gsm'")
    cdf = open_cdf(path, extra=extra)
    times = _times(cdf, f"{probe_id}_fgs_time")
    values = cdf_values(cdf, f"{probe_id}_fgs_{frame}", rows=times.size)
    return _vector_array(values, times, units="nT", frame=frame.upper(), path=path)


def read_state_position(
    path: Path | str,
    probe_id: str,
    *,
    frame: Literal["sse", "gse", "gsm"] = "sse",
    extra: str = "artemis",
) -> xr.DataArray:
    """SPDF state position in km from one Level 1 state file.

    ``frame`` picks ``<probe>_pos_sse`` (Moon-centred SSE, the default),
    ``<probe>_pos_gse`` or ``<probe>_pos_gsm`` (Earth-centred).
    """

    if frame not in {"sse", "gse", "gsm"}:
        raise ValueError("frame must be 'sse', 'gse', or 'gsm'")
    cdf = open_cdf(path, extra=extra)
    times = _times(cdf, f"{probe_id}_state_time")
    values = cdf_values(cdf, f"{probe_id}_pos_{frame}", rows=times.size)
    return _vector_array(values, times, units="km", frame=frame.upper(), path=path)


def read_esa_variable(
    path: Path | str,
    probe_id: str,
    *,
    species: Literal["i", "e"],
    mode: EsaMode,
    quantity: Literal["en_eflux", "density", "velocity_gse", "data_quality"],
    extra: str = "artemis",
) -> xr.DataArray:
    """One ESA Level 2 quantity for ions (``i``) or electrons (``e``) in one mode.

    Every record carries its sample duration (``<prefix>_delta_time``, NaN when the
    file has none) as the ``integration_time`` coordinate in seconds; moments also
    carry the mode's quality flags (``<prefix>_data_quality``) as ``data_quality``.
    """

    import xarray as xr

    if mode not in ESA_MODES:
        raise ValueError("mode must be 'reduced', 'full', or 'burst'")
    prefix = f"{probe_id}_pe{species}{ESA_MODES[mode]}"
    cdf = open_cdf(path, extra=extra)
    times = _times(cdf, f"{prefix}_time")
    values = cdf_values(cdf, f"{prefix}_{quantity}", rows=times.size)
    attrs: dict[str, Any] = {"source_file": str(path), "esa_mode": mode}
    integration = (
        INTEGRATION_COORD,
        ("time", _optional(cdf, f"{prefix}_delta_time", times.size), {"units": "s"}),
    )
    if quantity == "velocity_gse":
        array = _vector_array(values, times, units="km/s", frame="GSE", path=path, attrs=attrs)
    elif quantity in {"density", "data_quality"}:
        array = xr.DataArray(
            values.reshape(-1),
            dims=("time",),
            coords={"time": times},
            attrs={"units": "cm^-3" if quantity == "density" else "1", **attrs},
        )
    else:
        energy = cdf_values(cdf, f"{prefix}_en_eflux_yaxis", rows=times.size)
        array = xr.DataArray(
            values,
            dims=("time", "energy_bin"),
            coords={
                "time": times,
                "energy_bin": np.arange(values.shape[1]),
                "energy": (("time", "energy_bin"), energy, {"units": "eV"}),
            },
            attrs={"units": "eV/(cm^2 s sr eV)", **attrs},
        )
    array = array.assign_coords({integration[0]: integration[1]})
    if quantity in {"density", "velocity_gse"}:
        flags = _optional(cdf, f"{prefix}_data_quality", times.size)
        array = array.assign_coords(
            data_quality=("time", flags, {"source_variable": f"{prefix}_data_quality"})
        )
    return array


def _optional(cdf: CDF, name: str, rows: int) -> np.ndarray:
    info = cdf.cdf_info()
    if name not in (*info.zVariables, *info.rVariables):
        return np.full(rows, np.nan)
    return cdf_values(cdf, name, rows=rows).reshape(-1)


def _times(cdf: CDF, name: str) -> np.ndarray:
    seconds = cdf_raw(cdf, name).astype(float).reshape(-1)
    if seconds.size and not np.all(np.isfinite(seconds)):
        raise DecodeError(f"THEMIS time variable {name} has non-finite values")
    return np.asarray((seconds * 1e9).astype("int64").astype("datetime64[ns]"))


def _vector_array(
    values: np.ndarray,
    times: np.ndarray,
    *,
    units: str,
    frame: str,
    path: Path | str,
    attrs: dict[str, Any] | None = None,
) -> xr.DataArray:
    import xarray as xr

    vectors = values.reshape(-1, 3) if values.size else np.empty((0, 3))
    return xr.DataArray(
        vectors,
        dims=("time", "component"),
        coords={"time": times, "component": ["x", "y", "z"]},
        attrs={"units": units, "frame": frame, "source_file": str(path), **(attrs or {})},
    )


__all__ = [
    "COVERAGE_START",
    "ESA_MODES",
    "PROBE_IDS",
    "SPDF_DATA_URL",
    "SPDF_THEMIS_URL",
    "EsaMode",
    "artemis_dataset",
    "artemis_directory",
    "artemis_files",
    "artemis_filename",
    "artemis_remote_dir",
    "read_esa_variable",
    "read_fgm_field",
    "read_state_position",
]
