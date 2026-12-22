from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


def write_product(path, epoch_name, minutes, variables):
    """Write a small daily CDF with a TT2000 epoch and float or integer variables."""

    path.parent.mkdir(parents=True, exist_ok=True)
    epoch = cdfepoch.compute_tt2000([[2022, 3, 10, 0, m, 0, 0, 0, 0] for m in minutes])
    with CDF(path) as writer:
        writer.write_var(
            {
                "Variable": epoch_name,
                "Data_Type": CDF.CDF_TIME_TT2000,
                "Num_Elements": 1,
                "Rec_Vary": True,
                "Dim_Sizes": [],
            },
            var_data=np.asarray(epoch),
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


def _mag(store: spn.Store, version: str = "v01"):
    folder = store.raw_path(
        "solar_orbiter", "nasa-spdf", "mag", "science", "l2", "rtn-normal-1-minute", "2022"
    )
    path = folder / f"solo_l2_mag-rtn-normal-1-minute_20220310_{version}.cdf"
    write_product(
        path,
        "EPOCH",
        (0, 1, 2),
        {
            "B_RTN": (CDF.CDF_FLOAT, [[3, 4, 0], [1, np.nan, 0], [9, 0, 0]], np.nan),
            "QUALITY_FLAG": (CDF.CDF_UINT1, [4, 2, 254], 254),
        },
    )
    return path


def test_mag_reads_rtn_field_and_the_larger_is_better_quality_flag(tmp_path):
    store = spn.Store(tmp_path / "store")
    old = _mag(store, "v01")
    path = _mag(store, "v02")
    old.write_bytes(b"old")
    time = spn.period("2022-03-10", "2022-03-10T00:02")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")

    field = view.solar_orbiter.mag.magnetic_field.load(missing="error")

    assert field.files == (path,)
    assert field.xr.attrs["frame"] == "RTN"
    assert field.xr.attrs["dataset_id"] == "SOLO_L2_MAG-RTN-NORMAL-1-MINUTE"
    assert "time_reference" not in field.xr.attrs
    assert list(field.xr.component.values) == ["r", "t", "n"]
    np.testing.assert_allclose(field.xr, [[3, 4, 0], [1, np.nan, 0]])
    np.testing.assert_array_equal(field.xr.data_quality, [4, 2])
    good = field.where(field.xr.data_quality >= 3)
    assert np.isnan(good.xr.values[1]).all()


def test_swa_reads_pas_moments_at_interval_centers(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path(
        "solar_orbiter", "nasa-spdf", "swa", "science", "l2", "pas-grnd-mom", "2022"
    )
    variables = {
        "N": (CDF.CDF_REAL4, [5, -1e31, 7], -1e31),
        "V_RTN": (CDF.CDF_REAL4, [[400, 1, 2], [410, 0, 0], [420, 0, 0]], -1e31),
        "T": (CDF.CDF_REAL4, [10, 11, 12], -1e31),
        "TxTyTz_RTN": (CDF.CDF_REAL4, [[9, 10, 11], [9, 10, 11], [9, 10, 11]], -1e31),
        "V_SOLO_RTN": (CDF.CDF_FLOAT, [[1, 30, 0], [1, 30, 0], [1, 30, 0]], -1e31),
    }
    write_product(
        folder / "solo_l2_swa-pas-grnd-mom_20220310_v02.cdf", "Epoch", (0, 1, 2), variables
    )
    swa = spn.SolarOrbiter(store=store, time=spn.day("2022-03-10"), download="never").swa

    density = swa.proton_density.load(missing="warn")
    assert density.xr.time.values[1] == np.datetime64("2022-03-10T00:01:00", "ns")
    np.testing.assert_allclose(density.xr, [5, np.nan, 7])
    assert "data_quality" not in density.xr.coords
    assert density.xr.attrs["time_reference"] == "interval_center"
    for name, cdf_name, units in [
        ("velocity", "V_RTN", "km/s"),
        ("temperature", "T", "eV"),
        ("temperature_rtn", "TxTyTz_RTN", "eV"),
        ("spacecraft_velocity", "V_SOLO_RTN", "km/s"),
    ]:
        result = getattr(swa, name).load(missing="warn")
        assert result.xr.attrs["units"] == units
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, variables[cdf_name][1])


def test_missing_days_and_plan_offline(tmp_path):
    store = spn.Store(tmp_path / "store")
    mission = spn.SolarOrbiter(store=store, download="never")
    field = mission.mag.magnetic_field

    with pytest.warns(UserWarning, match="SOLO_L2_MAG-RTN-NORMAL-1-MINUTE"):
        empty = field.load(spn.day("2022-03-10"), missing="warn")
    assert empty.xr.shape == (0, 3)
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        (
            "not_downloaded",
            "mag/science/l2/rtn-normal-1-minute/2022/"
            "solo_l2_mag-rtn-normal-1-minute_20220310_v*.cdf",
        )
    ]
    with pytest.raises(spn.DatasetNotFoundError, match="20220310"):
        field.load(spn.day("2022-03-10"), missing="error")
    plan = mission.swa.velocity.plan(spn.period("2022-03-10", "2022-03-12"))
    assert [item.status for item in plan.files] == ["remote", "remote"]
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/solar-orbiter/swa/science/l2/pas-grnd-mom/2022/",
    )


def test_exploration_pages_and_schema():
    mission = spn.SolarOrbiter(download="never")
    assert set(mission.endpoints()) == {
        "mag.magnetic_field",
        "swa.proton_density",
        "swa.velocity",
        "swa.temperature",
        "swa.temperature_rtn",
        "swa.spacecraft_velocity",
    }
    schema = mission.mag.magnetic_field.schema()
    assert (schema.time_reference, schema.integration_seconds, schema.quality, schema.frame) == (
        None,
        60.0,
        "data_quality",
        "RTN",
    )
    assert mission.guide().url == "https://nkzono99.github.io/sopran/data/solar-orbiter/"
    assert mission.guide(language="en").url == (
        "https://nkzono99.github.io/sopran/en/data/solar-orbiter/"
    )
    assert "larger is better" in mission.guide(language="en").markdown
    assert "view.solar_orbiter.mag.magnetic_field" in mission.example().markdown
    with pytest.raises(AttributeError, match="available: mag, swa"):
        mission.instrument("epd")


@pytest.mark.network
def test_real_spdf_solar_orbiter_and_offline_replay(tmp_path):
    store = spn.Store(tmp_path / "store")
    time = spn.period("2022-03-10", "2022-03-10T01:00")
    mission = spn.SolarOrbiter(store=store, time=time, download="missing")
    for variable in (mission.mag.magnetic_field, mission.swa.proton_density):
        acquired = variable.load(missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(variable.load(download="never").xr)
