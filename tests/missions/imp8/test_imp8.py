from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


def write_product(path, epoch, variables):
    """Write a small daily CDF with a CDF_EPOCH ``Epoch`` and float or integer variables."""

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


def epoch(seconds):
    times = cdfepoch.compute_epoch([[1978, 1, 10, 0, s // 60, s % 60, 0] for s in seconds])
    return ("Epoch", CDF.CDF_EPOCH, times)


def test_mag_and_orbit_read_fields_positions_flags_and_fill(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("imp8", "nasa-spdf", "mag", "mag_15sec_cdaweb", "1978")
    path = folder / "i8_15sec_mag_19780110_v03.cdf"
    variables = {
        "B_Vector_GSE": (CDF.CDF_FLOAT, [[3, 4, 0], [1, 9999.99, 0], [9, 0, 0]], 9999.99),
        "B_Vector_GSM": (CDF.CDF_FLOAT, [[3, 0, 4], [1, 0, 0], [9, 0, 0]], 9999.99),
        "F1_Average_B_15s": (CDF.CDF_FLOAT, [5, 1.5, 9], 9999.99),
        "SW_flag": (CDF.CDF_INT1, [0, 1, 9], 9),
        "SC_Pos_GSE": (CDF.CDF_FLOAT, [[30, 10, 5]] * 3, 999.99),
        "SC_Pos_GSM": (CDF.CDF_FLOAT, [[30, 8, 8]] * 3, 999.99),
    }
    write_product(path, epoch([0, 15, 30]), variables)
    (folder / "i8_15sec_mag_19780110_v02.cdf").write_bytes(b"old")
    time = spn.period("1978-01-10", "1978-01-10T00:00:20Z")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")

    field = view.imp8.mag.magnetic_field.load(missing="error")
    gsm = view.imp8.mag.magnetic_field_gsm.load(missing="error")
    flag = spn.load(
        "imp8.mag.solar_wind_flag", spn.day("1978-01-10"), store=store, download="never"
    )
    position = view.imp8.orbit.spacecraft_position.load(missing="error")

    assert field.files == (path,)
    assert field.xr.attrs["frame"] == "GSE"
    assert field.xr.attrs["dataset_id"] == "I8_15SEC_MAG"
    assert field.xr.attrs.get("time_reference") is None
    assert "data_quality" not in field.xr.coords
    np.testing.assert_allclose(field.xr, [[3, 4, 0], [1, np.nan, 0]])
    assert gsm.xr.attrs["frame"] == "GSM"
    np.testing.assert_allclose(flag.xr, [0, 1, np.nan])
    assert position.xr.attrs["units"] == "Re"
    np.testing.assert_allclose(position.xr[0], [30, 10, 5])


def test_plasma_reads_fits_and_region(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("imp8", "nasa-spdf", "plasma_mit", "mitplasma_h0", "1978")
    variables = {
        "proton_density_fit": (CDF.CDF_FLOAT, [5, 9999.0, 7], 9999.0),
        "V_fit": (CDF.CDF_FLOAT, [400, 410, 420], 9999.0),
        "protonV_thermal_fit": (CDF.CDF_FLOAT, [40, 41, 42], 9999.0),
        "EW_flowangle_best": (CDF.CDF_FLOAT, [-1, 0, 2], 9999.0),
        "Region": (CDF.CDF_BYTE, [1, 3, 9], 9),
    }
    write_product(folder / "i8_h0_mitplasma_19780110_v01.cdf", epoch([0, 60, 120]), variables)
    plasma = spn.Imp8(store=store, time=spn.day("1978-01-10"), download="never").plasma

    density = plasma.proton_density.load(missing="warn")
    assert density.xr.time.values[1] == np.datetime64("1978-01-10T00:01:00", "ns")
    np.testing.assert_allclose(density.xr, [5, np.nan, 7])
    np.testing.assert_allclose(plasma.region.load().xr, [1, 3, np.nan])
    for name, cdf_name, units in [
        ("flow_speed", "V_fit", "km/s"),
        ("thermal_speed", "protonV_thermal_fit", "km/s"),
        ("flow_angle_ew", "EW_flowangle_best", "deg"),
    ]:
        result = getattr(plasma, name).load(missing="warn")
        assert result.xr.attrs["units"] == units
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, variables[cdf_name][1])


def test_missing_days_plan_and_coverage_offline(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    imp8 = spn.Imp8(store=store, download="never")
    field = imp8.mag.magnetic_field

    with pytest.warns(UserWarning, match="I8_15SEC_MAG"):
        empty = field.load(spn.day("1978-01-10"), missing="warn")
    assert empty.xr.shape == (0, 3)
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        ("not_downloaded", "mag/mag_15sec_cdaweb/1978/i8_15sec_mag_19780110_v*.cdf")
    ]
    with pytest.raises(spn.DatasetNotFoundError, match="19780110"):
        field.load(spn.day("1978-01-10"), missing="error")

    plan = imp8.plasma.proton_density.plan(spn.period("1973-10-30", "1973-11-02"))
    assert [item.status for item in plan.files] == ["unavailable", "remote", "remote"]
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/imp/imp8/plasma_mit/mitplasma_h0/1973/",
    )
    mag_plan = imp8.mag.magnetic_field.plan(spn.period("1973-10-29", "1973-10-31"))
    assert [item.status for item in mag_plan.files] == ["unavailable", "remote"]


def test_exploration_pages_and_schema():
    imp8 = spn.Imp8(download="never")
    assert set(imp8.endpoints()) == {
        "mag.magnetic_field",
        "mag.magnetic_field_gsm",
        "mag.magnetic_field_magnitude",
        "mag.solar_wind_flag",
        "orbit.spacecraft_position",
        "orbit.spacecraft_position_gsm",
        "plasma.proton_density",
        "plasma.flow_speed",
        "plasma.thermal_speed",
        "plasma.flow_angle_ew",
        "plasma.region",
    }
    schema = imp8.mag.magnetic_field.schema()
    assert (schema.time_reference, schema.integration_seconds, schema.quality, schema.frame) == (
        None,
        15.36,
        None,
        "GSE",
    )
    assert imp8.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/imp8/"
    assert "I8_H0_MITPLASMA" in "\n".join(imp8.plasma.region.info().lines)
    assert "view.imp8.plasma.region" in imp8.example().markdown
    with pytest.raises(AttributeError, match="available: mag, orbit, plasma"):
        imp8.instrument("cpme")


@pytest.mark.network
def test_real_spdf_imp8_and_offline_replay(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    time = spn.period("1978-01-10", "1978-01-10T02:00")
    mission = spn.Imp8(store=store, time=time, download="missing")
    for instrument in (mission.mag, mission.orbit, mission.plasma):
        for name, variable in instrument.variables().items():
            acquired = variable.load(missing="error")
            assert acquired.xr.sizes["time"] > 0, name
            assert acquired.xr.identical(variable.load(download="never").xr)
