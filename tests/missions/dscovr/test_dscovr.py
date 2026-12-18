from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


def write_product(path, epoch, variables):
    """Write a small daily CDF with ``Epoch`` and float or integer variables."""

    path.parent.mkdir(parents=True, exist_ok=True)
    epoch_name, epoch_type, epoch_values = epoch
    with CDF(path) as writer:
        writer.write_var(
            {
                "Variable": epoch_name,
                "Data_Type": epoch_type,
                "Num_Elements": 1,
                "Rec_Vary": True,
                "Dim_Sizes": [],
            },
            var_data=np.asarray(epoch_values),
        )
        for name, (dtype, values, fill) in variables.items():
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
                var_attrs={"DEPEND_0": epoch_name, "FILLVAL": fill},
            )


def mag_epoch():
    times = cdfepoch.compute_epoch([[2017, 9, 7, 0, 0, s, 0] for s in (0, 1, 2)])
    return ("Epoch1", CDF.CDF_EPOCH, times)


def fc_epoch():
    times = cdfepoch.compute_tt2000([[2017, 9, 7, 0, m, 0, 0, 0, 0] for m in (0, 1, 2)])
    return ("Epoch", CDF.CDF_TIME_TT2000, times)


def test_mag_reads_field_quality_fill_and_newest_version(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("dscovr", "nasa-spdf", "h0", "mag", "2017")
    path = folder / "dscovr_h0_mag_20170907_v02.cdf"
    write_product(
        path,
        mag_epoch(),
        {
            "B1GSE": (CDF.CDF_FLOAT, [[3, 4, 0], [1, -1e31, 0], [9, 0, 0]], -1e31),
            "B1F1": (CDF.CDF_FLOAT, [5, 8, 9], -1e31),
            "B1RTN": (CDF.CDF_FLOAT, [[-3, -4, 0], [-1, 0, 0], [-9, 0, 0]], -1e31),
            "FLAG1": (CDF.CDF_INT2, [0, 1, -32768], -32768),
        },
    )
    (folder / "dscovr_h0_mag_20170907_v01.cdf").write_bytes(b"old")
    time = spn.period("2017-09-07", "2017-09-07T00:00:02Z")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")

    field = view.dscovr.mag.magnetic_field.load(missing="error")
    rtn = view.dscovr.mag.magnetic_field_rtn.load(missing="error")
    magnitude = spn.load("dscovr.mag.magnetic_field_magnitude", time, store=store, download="never")

    assert field.files == (path,)
    assert field.xr.attrs["frame"] == "GSE"
    assert field.xr.attrs["dataset_id"] == "DSCOVR_H0_MAG"
    assert field.xr.attrs["time_reference"] == "interval_center"
    np.testing.assert_allclose(field.xr, [[3, 4, 0], [1, np.nan, 0]])
    np.testing.assert_array_equal(field.xr.data_quality, [0, 1])
    assert list(rtn.xr.component.values) == ["r", "t", "n"]
    assert rtn.xr.attrs["frame"] == "RTN"
    np.testing.assert_allclose(magnitude.xr, [5, 8])


def test_fc_reads_tt2000_moments_and_quality(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("dscovr", "nasa-spdf", "h1", "faraday_cup", "2017")
    variables = {
        "Np": (CDF.CDF_FLOAT, [5, -1e31, 7], -1e31),
        "V_GSE": (CDF.CDF_FLOAT, [[-400, 1, 2], [-410, 0, 0], [-420, 0, 0]], -1e31),
        "THERMAL_SPD": (CDF.CDF_FLOAT, [40, 41, 42], -1e31),
        "THERMAL_TEMP": (CDF.CDF_FLOAT, [9e4, 1e5, 1.1e5], -1e31),
        "DQF": (CDF.CDF_UINT4, [0, 1, 0], 4294967295),
    }
    write_product(folder / "dscovr_h1_fc_20170907_v01.cdf", fc_epoch(), variables)
    fc = spn.Dscovr(store=store, time=spn.day("2017-09-07"), download="never").fc

    density = fc.proton_density.load(missing="warn")
    assert density.xr.time.values[1] == np.datetime64("2017-09-07T00:01:00", "ns")
    np.testing.assert_allclose(density.xr, [5, np.nan, 7])
    np.testing.assert_array_equal(density.xr.data_quality, [0, 1, 0])
    for name, cdf_name, units in [
        ("velocity", "V_GSE", "km/s"),
        ("thermal_speed", "THERMAL_SPD", "km/s"),
        ("proton_temperature", "THERMAL_TEMP", "K"),
    ]:
        result = getattr(fc, name).load(missing="warn")
        assert result.xr.attrs["units"] == units
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, variables[cdf_name][1])


def test_orbit_positions_have_no_quality_coordinate(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("dscovr", "nasa-spdf", "orbit", "pre_or", "2017")
    epoch = ("Epoch", CDF.CDF_EPOCH, mag_epoch()[2])
    write_product(
        folder / "dscovr_orbit_pre_20170907_v01.cdf",
        epoch,
        {
            "GSE_POS": (CDF.CDF_DOUBLE, [[1.5e6, 0, 0]] * 3, -1e31),
            "MOON_GSE_POS": (CDF.CDF_DOUBLE, [[3.8e5, 0, 0]] * 3, -1e31),
        },
    )
    orbit = spn.Dscovr(store=store, time=spn.day("2017-09-07"), download="never").orbit
    moon = orbit.moon_position.load(missing="warn")
    assert "data_quality" not in moon.xr.coords
    assert moon.xr.attrs["frame"] == "GSE"
    assert moon.xr.attrs["time_reference"] == "instant"
    np.testing.assert_allclose(orbit.spacecraft_position.load().xr[:, 0], 1.5e6)


def test_missing_days_plan_and_coverage_offline(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    dscovr = spn.Dscovr(store=store, download="never")
    field = dscovr.mag.magnetic_field

    with pytest.warns(UserWarning, match="DSCOVR_H0_MAG"):
        empty = field.load(spn.day("2017-09-07"), missing="warn")
    assert empty.xr.shape == (0, 3)
    assert empty.xr.data_quality.shape == (0,)
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        ("not_downloaded", "h0/mag/2017/dscovr_h0_mag_20170907_v*.cdf")
    ]
    with pytest.raises(spn.DatasetNotFoundError, match="20170907"):
        field.load(spn.day("2017-09-07"), missing="error")

    early = dscovr.fc.velocity.load(spn.period("2016-06-02T12:00", "2016-06-03T01:00"))
    assert [unit.reason for unit in early.missing] == ["outside_coverage", "not_downloaded"]
    plan = dscovr.fc.velocity.plan(spn.period("2016-06-02", "2016-06-05"))
    assert [item.status for item in plan.files] == ["unavailable", "remote", "remote"]
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/dscovr/h1/faraday_cup/2016/",
    )
    # The orbit product has no coverage start: every day is looked up.
    orbit_plan = dscovr.orbit.spacecraft_position.plan(spn.day("2015-02-11"))
    assert [item.status for item in orbit_plan.files] == ["remote"]


def test_exploration_pages_and_schema():
    dscovr = spn.Dscovr(download="never")
    assert set(dscovr.endpoints()) == {
        "mag.magnetic_field",
        "mag.magnetic_field_magnitude",
        "mag.magnetic_field_rtn",
        "fc.proton_density",
        "fc.velocity",
        "fc.thermal_speed",
        "fc.proton_temperature",
        "orbit.spacecraft_position",
        "orbit.moon_position",
    }
    schema = dscovr.fc.velocity.schema()
    assert (schema.time_reference, schema.integration_seconds, schema.quality, schema.frame) == (
        "interval_center",
        60.0,
        "data_quality",
        "GSE",
    )
    assert dscovr.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/dscovr/"
    assert "DSCOVR_H1_FC" in "\n".join(dscovr.fc.velocity.info().lines)
    assert "view.dscovr.mag.magnetic_field" in dscovr.example().markdown
    with pytest.raises(ValueError, match="requires a time range"):
        dscovr.mag.magnetic_field.plan()
    with pytest.raises(AttributeError, match="available: mag, fc, orbit"):
        dscovr.instrument("swe")


@pytest.mark.network
def test_real_spdf_dscovr_and_offline_replay(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    time = spn.period("2017-09-07", "2017-09-07T00:10")
    mission = spn.Dscovr(store=store, time=time, download="missing")
    for instrument in (mission.mag, mission.fc, mission.orbit):
        for name, variable in instrument.variables().items():
            acquired = variable.load(missing="error")
            assert acquired.xr.sizes["time"] > 0, name
            assert np.isfinite(acquired.xr).any(), name
            assert acquired.xr.identical(variable.load(download="never").xr)
    assert mission.mag.magnetic_field.load(download="never").xr.sizes["time"] == 600
