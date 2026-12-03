from pathlib import Path

import numpy as np
import pytest
import xarray as xr

import sopran as spn


def field(values):
    values = np.asarray(values)
    dims = ("time", "component")
    data = xr.DataArray(
        values,
        dims=dims,
        coords={
            "time": np.arange(len(values)),
            "component": ["x", "y", "z"],
            "data_quality": ("time", np.arange(len(values))),
        },
        attrs={"units": "nT", "frame": "GSE", "time_scale": "UTC"},
    )
    return spn.SopranArray(
        "field",
        spn.day("2008-02-01"),
        spn.VariableSchema("field", dims, "nT", frame="GSE"),
        (Path("mag.cdf"),),
        xr=data,
    )


def test_magnitude_preserves_scalar_coordinates_units_and_provenance():
    source = field([[3, 4, 12], [0, 0, 0], [1, np.nan, 2], [np.inf, 0, 0]])
    result = source.vector_magnitude()
    np.testing.assert_allclose(result.xr, [13, 0, np.nan, np.nan])
    np.testing.assert_array_equal(result.xr.data_quality, source.xr.data_quality)
    assert result.xr.dims == ("time",)
    assert result.xr.attrs == {"units": "nT", "time_scale": "UTC"}
    assert result.schema.frame is None
    assert result.files == source.files
    assert result.metadata["operations"][-1]["operation"] == "vector_magnitude"


def test_mva_recovers_known_rotated_axes_and_uncentered_projection():
    # The columns of rotation are the principal directions in the source frame.
    rotation = np.array([[0.8, -0.6, 0], [0.6, 0.8, 0], [0, 0, 1]])
    displacements = np.diag([3, 2, 1]) @ rotation.T
    mean = np.array([10, 20, 30])
    samples = np.vstack([displacements, -displacements]) + mean
    source = field(np.vstack([samples, [np.nan, 0, 0]])).sel(component=["z", "y", "x"])
    result = source.minimum_variance()
    assert result.attrs["sample_count"] == 6
    assert result.attrs["source_frame"] == "GSE"
    assert result.attrs["source_files"] == ("mag.cdf",)
    assert list(result.axis.values) == ["maximum", "intermediate", "minimum"]
    np.testing.assert_array_equal(result.axis_resolved, [True, True, True])
    np.testing.assert_array_equal(result.valid_sample, [True] * 6 + [False])
    np.testing.assert_allclose(result.eigenvalue, [3, 4 / 3, 1 / 3])
    assert result.eigenvalue.attrs["units"] == "(nT)^2"
    np.testing.assert_allclose(result.mean_vector, mean)
    np.testing.assert_allclose(result.basis, rotation.T, atol=1e-14)
    np.testing.assert_allclose(result.rotated[:-1], samples @ rotation)
    assert np.isnan(result.rotated[-1]).all()


@pytest.mark.parametrize(
    ("samples", "resolved"),
    [
        ([[0.1, 0.2, 0.7]] * 7, [False, False, False]),
        ([[-2, 0, 0], [0, 0, 0], [2, 0, 0]], [True, False, False]),
        ([[2, 0, 0], [-2, 0, 0], [0, 2, 0], [0, -2, 0]], [False, False, True]),
    ],
)
def test_mva_marks_only_nonunique_directions(samples, resolved):
    result = field(samples).minimum_variance()
    np.testing.assert_array_equal(result.axis_resolved, resolved)
    np.testing.assert_array_equal(np.isfinite(result.basis).all("component"), resolved)
    np.testing.assert_array_equal(np.isfinite(result.rotated).all("time"), resolved)


def test_mva_requires_finite_vectors_and_both_methods_require_three_components():
    source = field([[1, 2, 3], [3, 4, 5], [0, np.nan, 2]])
    with pytest.raises(ValueError, match="three finite"):
        source.minimum_variance()
    pair = source.isel(component=[0, 1])
    for method in (pair.vector_magnitude, pair.minimum_variance):
        with pytest.raises(ValueError, match="three Cartesian"):
            method()
