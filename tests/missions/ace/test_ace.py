from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


def write_product(path, variables):
    path.parent.mkdir(parents=True)
    epochs = cdfepoch.compute_epoch([[2008, 2, 1, 0, 0, s, 0] for s in (0, 16, 32)])
    with CDF(path) as writer:
        for name, dtype, values, attrs in [
            ("Epoch", CDF.CDF_EPOCH, epochs, {}),
            *[
                (name, CDF.CDF_FLOAT, values, {"DEPEND_0": "Epoch", "FILLVAL": -1e31})
                for name, values in variables.items()
            ],
        ]:
            data = np.asarray(values)
            writer.write_var(
                {
                    "Variable": name,
                    "Data_Type": dtype,
                    "Num_Elements": 1,
                    "Rec_Vary": True,
                    "Dim_Sizes": list(data.shape[1:]),
                },
                var_data=data,
                var_attrs=attrs,
            )


def test_mag_local_cdf_version_quality_and_native_magnitude(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("ace", "nasa-spdf", "mag", "level_2_cdaweb", "mfi_h0", "2008")
    path = folder / "ac_h0_mfi_20080201_v10.cdf"
    write_product(
        path,
        {
            "BGSEc": [[3, 4, 0], [1, -1e31, 0], [9, 0, 0]],
            "Magnitude": [6, 8, 9],
            "Q_FLAG": [0, 1, 2],
        },
    )
    (folder / "ac_h0_mfi_20080201_v9.cdf").write_bytes(b"old")
    time = spn.period("2008-02-01", "2008-02-01T00:00:32Z")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")
    result = view.ace.mag.magnetic_field.load(missing="error")
    assert result.files == (path,)
    assert result.xr.attrs["frame"] == "GSE"
    assert result.xr.attrs["time_reference"] == "interval_start"
    np.testing.assert_array_equal(result.xr.data_quality, [0, 1])
    np.testing.assert_allclose(result.xr, [[3, 4, 0], [1, np.nan, 0]])
    np.testing.assert_allclose(result.vector_magnitude().xr, [5, np.nan])
    magnitude = spn.load("ace.mag.magnetic_field_magnitude", time, store=store, download="never")
    np.testing.assert_allclose(magnitude.xr, [6, 8])


def test_swepam_reads_plasma_and_spacecraft_position(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("ace", "nasa-spdf", "swepam", "level_2_cdaweb", "swe_h0", "2008")
    variables = {
        "Np": [3, 4, 5],
        "Tpr": [5e4, 6e4, 7e4],
        "Vp": [400, 410, 420],
        "V_GSE": [[-400, 0, 0], [-410, 0, 0], [-420, 0, 0]],
        "SC_pos_GSE": [[1.4e6, 0, 0], [1.4e6, 1, 2], [1.4e6, 2, 3]],
    }
    write_product(folder / "ac_h0_swe_20080201_v01.cdf", variables)
    swepam = spn.Ace(store=store, time=spn.day("2008-02-01"), download="never").swepam
    for name, cdf_name, units in [
        ("proton_density", "Np", "cm^-3"),
        ("velocity", "V_GSE", "km/s"),
        ("proton_speed", "Vp", "km/s"),
        ("radial_proton_temperature", "Tpr", "K"),
        ("spacecraft_position", "SC_pos_GSE", "km"),
    ]:
        result = getattr(swepam, name).load(missing="error")
        assert result.xr.attrs["units"] == units
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, variables[cdf_name])


def test_missing_days_offline(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    field = spn.Ace(store=store, time=spn.day("2008-02-01"), download="never").mag.magnetic_field
    with pytest.warns(UserWarning, match="AC_H0_MFI"):
        empty = field.load(missing="warn")
    assert empty.files == ()
    assert empty.xr.shape == (0, 3)
    assert empty.xr.data_quality.shape == (0,)
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        ("not_downloaded", "mag/level_2_cdaweb/mfi_h0/2008/ac_h0_mfi_20080201_v*.cdf")
    ]
    assert empty.missing[0].time == spn.day("2008-02-01")
    with pytest.raises(spn.DatasetNotFoundError, match="20080201"):
        field.load(missing="error")


def test_plan_coverage_and_no_records(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("ace", "nasa-spdf", "mag", "level_2_cdaweb", "mfi_h0", "2008")
    write_product(
        folder / "ac_h0_mfi_20080201_v10.cdf",
        {"BGSEc": [[3, 4, 0]] * 3, "Magnitude": [5, 5, 5], "Q_FLAG": [0, 0, 0]},
    )
    ace = spn.Ace(store=store, download="never")
    field = ace.mag.magnetic_field

    plan = field.plan(spn.period("2008-02-01", "2008-02-03"))
    late = field.load(spn.period("2008-02-01T12:00", "2008-02-01T13:00"))
    early = field.load(spn.period("1997-09-01T12:00", "1997-09-02T01:00"))

    assert isinstance(plan, spn.LoadPlan) and plan.dataset_id == "ace.mag.magnetic_field"
    assert [item.status for item in plan.files] == ["local", "remote"]
    assert plan.files[0].provider_path.endswith("ac_h0_mfi_20080201_v10.cdf")
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/ace/mag/level_2_cdaweb/mfi_h0/2008/",
    )
    assert [unit.reason for unit in late.missing] == ["no_records"]
    assert late.files and late.to_xarray().sizes["time"] == 0
    assert [unit.reason for unit in early.missing] == ["outside_coverage", "not_downloaded"]
    assert field.plan(spn.day("1997-09-01")).files[0].status == "unavailable"
    schema = field.schema()
    assert (schema.time_reference, schema.integration_seconds, schema.quality) == (
        "interval_start",
        16.0,
        "data_quality",
    )
    assert ace.swepam.velocity.schema().integration_seconds == 64.0
    assert set(ace.endpoints()) == {
        "mag.magnetic_field",
        "mag.magnetic_field_magnitude",
        "swepam.proton_density",
        "swepam.velocity",
        "swepam.proton_speed",
        "swepam.spacecraft_position",
        "swepam.radial_proton_temperature",
    }
    assert ace.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/ace/"


@pytest.mark.network
def test_real_spdf_ace_observations_and_offline_replay(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    time = spn.period("2008-02-01", "2008-02-01T00:15")
    mission = spn.Ace(store=store, time=time, download="missing")
    for instrument in (mission.mag, mission.swepam):
        for definition in instrument.schema().variables:
            variable = getattr(instrument, definition.name)
            acquired = variable.load(missing="error")
            assert acquired.xr.sizes["time"] == (57 if instrument is mission.mag else 14)
            assert np.isfinite(acquired.xr).any()
            assert acquired.xr.identical(variable.load(download="never").xr)
    field = mission.mag.magnetic_field.load(download="never")
    result = field.where(field.xr.data_quality == 0).minimum_variance()
    basis = result.basis.values
    np.testing.assert_allclose(basis @ basis.T, np.eye(3), atol=1e-12)
