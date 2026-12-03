"""Operations on Cartesian vector time series."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from sopran.core.data import SopranArray
from sopran.core.schema import VariableSchema

if TYPE_CHECKING:
    import xarray as xr


def _vector_series(source: SopranArray) -> xr.DataArray:
    array: xr.DataArray = source.to_xarray()
    if set(array.dims) != {"time", "component"} or array.sizes["component"] != 3:
        raise ValueError("Expected a time series with three Cartesian components")
    if not array.get_index("component").is_unique or array.dtype.kind not in "fiu":
        raise ValueError("Expected real vector values with distinct component labels")
    return array.transpose("time", "component")


def vector_magnitude(source: SopranArray) -> SopranArray:
    import xarray as xr

    array = _vector_series(source)
    values = np.asarray(array, dtype=float)
    norm = np.hypot.reduce(values, axis=1)
    norm[~np.isfinite(values).all(axis=1)] = np.nan
    name = f"{source.name}_magnitude"
    units = array.attrs.get("units", source.schema.units)
    attrs = {
        key: array.attrs[key]
        for key in (
            "dataset_id",
            "time_scale",
            "time_reference",
            "physical_validity",
            "calibration_status",
            "usage_hint",
        )
        if key in array.attrs
    }
    if units is not None:
        attrs["units"] = units
    result = xr.DataArray(
        norm,
        dims=("time",),
        name=name,
        coords={k: v for k, v in array.coords.items() if "component" not in v.dims},
        attrs=attrs,
    )
    return replace(
        source,
        name=name,
        schema=VariableSchema(name, ("time",), units),
        xr=result,
        operations=(
            *source.operations,
            {"operation": "vector_magnitude", "parameters": {"source": source.name}},
        ),
    )


def minimum_variance(source: SopranArray) -> xr.Dataset:
    import xarray as xr

    array = _vector_series(source)
    labels = array.get_index("component")
    if set(labels) == {"x", "y", "z"}:
        array = array.sel(component=["x", "y", "z"])
    values = np.asarray(array, dtype=float)
    valid = np.isfinite(values).all(axis=1)
    samples = values[valid]
    if len(samples) < 3:
        raise ValueError("Minimum variance analysis requires at least three finite vectors")

    offsets = samples - samples[0]
    mean_offset = offsets.mean(axis=0)
    mean = samples[0] + mean_offset
    centered = offsets - mean_offset
    variances, columns = np.linalg.eigh(centered.T @ centered / len(samples))
    variances = np.maximum(variances[::-1], 0)
    basis = columns[:, ::-1].T.copy()
    # Orient the outer axes deterministically, then complete the right-handed basis.
    for index in (0, 2):
        axis = basis[index]
        if axis[np.argmax(np.abs(axis))] < 0:
            axis *= -1
    basis[1] = np.cross(basis[2], basis[0])
    high, low = -np.diff(variances) > 64 * np.finfo(float).eps * variances[0]
    resolved = np.array([high, high and low, low])
    basis[~resolved] = np.nan
    rotated = np.full(values.shape, np.nan)
    rotated[valid] = samples @ basis.T

    result = xr.Dataset(
        data_vars={
            "eigenvalue": ("axis", variances),
            "axis_resolved": ("axis", resolved),
            "basis": (("axis", "component"), basis),
            "mean_vector": ("component", mean),
            "rotated": (("time", "axis"), rotated),
            "valid_sample": ("time", valid),
        },
        coords={
            **{k: v for k, v in array.coords.items() if "component" not in v.dims},
            "component": array.component,
            "axis": ["maximum", "intermediate", "minimum"],
        },
        attrs={
            "source": source.name,
            "sample_count": len(samples),
            "source_files": tuple(str(path) for path in source.files),
        },
    )
    units = array.attrs.get("units", source.schema.units)
    if units is not None:
        result.eigenvalue.attrs["units"] = f"({units})^2"
        result.rotated.attrs["units"] = result.mean_vector.attrs["units"] = units
    frame = array.attrs.get("frame", source.schema.frame)
    if frame is not None:
        result.attrs["source_frame"] = frame
        result.basis.attrs["frame"] = result.mean_vector.attrs["frame"] = frame
    return result
