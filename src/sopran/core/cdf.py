"""ISTP CDF decoding shared by SPDF mission readers."""

from __future__ import annotations

from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from sopran.core.errors import BackendError, DecodeError

if TYPE_CHECKING:
    from cdflib import CDF


def open_cdf(path: Path | str, *, extra: str) -> CDF:
    try:
        from cdflib import CDF
    except ImportError as exc:
        raise BackendError(
            f'cdflib is required to read CDF files. Install it with: pip install "sopran[{extra}]"'
        ) from exc
    try:
        return CDF(str(path))
    except Exception as exc:  # cdflib uses several exception types for broken files.
        raise DecodeError(f"Could not open CDF file: {path}") from exc


def cdf_raw(cdf: CDF, name: str) -> np.ndarray:
    try:
        data = cdf.varget(name)
    except ValueError as exc:
        if str(exc).startswith("No records found for variable "):
            return np.empty((0, *cdf.varinq(name).Dim_Sizes))
        raise DecodeError(f"Could not read CDF variable {name}") from exc
    return np.empty(0) if data is None else np.asarray(data)


def cdf_values(cdf: CDF, name: str, *, rows: int) -> np.ndarray:
    values = cdf_raw(cdf, name).astype(float)
    if values.ndim == 0 or values.shape[0] != rows:
        raise DecodeError(f"CDF variable {name} has shape {values.shape}, expected {rows} records")
    fill = cdf.varattsget(name).get("FILLVAL")
    if fill is not None:
        fill_value = float(np.asarray(fill).reshape(-1)[0])
        if isfinite(fill_value):
            values[np.isclose(values, fill_value, rtol=1e-6, atol=0.0)] = np.nan
    return values


def cdf_epoch(cdf: CDF, name: str) -> np.ndarray:
    from cdflib import cdfepoch

    raw = cdf_raw(cdf, name).reshape(-1)
    if not raw.size:
        return np.empty(0, dtype="datetime64[ns]")
    fill = cdf.varattsget(name).get("FILLVAL")
    valid = np.isfinite(raw)
    if fill is not None:
        valid &= raw != fill
    result = np.full(raw.shape, np.datetime64("NaT", "ns"))
    if valid.any():
        result[valid] = cdfepoch.to_datetime(raw[valid])
    return result
