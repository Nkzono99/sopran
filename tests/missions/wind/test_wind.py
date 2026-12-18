from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


@pytest.mark.parametrize("use_share", [False, True])
def test_wind_swe_reads_newest_daily_cdf_with_native_epoch_and_quality(tmp_path, use_share) -> None:
    source = spn.Store(tmp_path / "source")
    store = (
        spn.Store(tmp_path / "local", shared_raw_root=source.raw_path()) if use_share else source
    )
    parts = ("wind", "nasa-spdf", "swe", "swe_k0", "2009")
    directory = source.raw_path(*parts)
    directory.mkdir(parents=True)
    (directory / "wi_k0_swe_20090309_v9.cdf").write_bytes(b"old")
    path = directory / "wi_k0_swe_20090309_v10.cdf"
    with CDF(path) as writer:
        for name, dtype, values, attrs in (
            (
                "Epoch",
                CDF.CDF_EPOCH,
                cdfepoch.compute_epoch([[2009, 3, 9, 0, 0, 0, 500], [2009, 3, 9, 0, 1, 0, 0]]),
                {},
            ),
            ("Np", CDF.CDF_FLOAT, [5, 7], {"DEPEND_0": "Epoch"}),
            ("QF_Np", CDF.CDF_INT4, [130, 0], {}),
            ("Delta_time", CDF.CDF_DOUBLE, [14629.5, 9999000.0], {"FILLVAL": -1e31}),
        ):
            writer.write_var(
                {
                    "Variable": name,
                    "Data_Type": dtype,
                    "Num_Elements": 1,
                    "Rec_Vary": True,
                    "Dim_Sizes": [],
                },
                var_data=np.asarray(values),
                var_attrs=attrs,
            )
    time = spn.period("2009-03-09T00:00:00", "2009-03-09T00:01:00")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")
    result = view.wind.swe.proton_density.load(missing="error")
    array = result.to_xarray()
    assert result.files == (store.raw_path(*parts, path.name),)
    np.testing.assert_array_equal(array.values, [5.0])
    np.testing.assert_array_equal(array.data_quality.values, [130])
    assert array.time.values[0] == np.datetime64("2009-03-09T00:00:00.500")
    np.testing.assert_allclose(array.integration_time.values, [29.259])
    assert result.availability is not None and result.availability.complete
    whole_day = view.wind.swe.proton_density.load(spn.day("2009-03-09"))
    assert np.isnan(whole_day.to_xarray().integration_time.values[1])
    schema = result.schema
    assert (schema.time_reference, schema.integration_seconds, schema.quality) == (
        "interval_center",
        None,
        "data_quality",
    )


def test_wind_plan_and_missing_reasons_without_network(tmp_path, monkeypatch) -> None:
    from sopran.core import archive

    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    wind = spn.Wind(store=spn.Store(tmp_path), download="never")
    time = spn.period("1994-11-12", "1994-11-14")

    plan = wind.mfi.magnetic_field.plan(time)
    field = wind.mfi.magnetic_field.load(time)

    assert isinstance(plan, spn.LoadPlan) and plan.dataset_id == "wind.mfi.magnetic_field"
    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert plan.files[1].provider_path == "mfi/mfi_h0/1994/wi_h0_mfi_19941113_v*.cdf"
    assert [unit.reason for unit in field.missing] == ["outside_coverage", "not_downloaded"]
    assert field.to_xarray().shape == (0, 3)
    assert field.schema.integration_seconds == 60.0
    with pytest.warns(UserWarning, match="WI_H0_MFI"):
        wind.mfi.magnetic_field.load(time, missing="warn")
    with pytest.raises(spn.DatasetNotFoundError, match="wi_h0_mfi_19941113"):
        wind.mfi.magnetic_field.load(time, missing="error")
    assert set(wind.endpoints()) == {
        "swe.proton_density",
        "swe.velocity",
        "swe.thermal_speed",
        "mfi.magnetic_field",
        "pm.proton_density",
        "pm.proton_velocity",
        "pm.proton_temperature",
        "pm.alpha_density",
        "pm.alpha_velocity",
        "pm.alpha_temperature",
        "elm2.spacecraft_potential",
        "elm2.electron_density",
        "elm2.electron_velocity",
        "elm2.electron_temperature",
        "elm2.electron_thermal_speed",
    }
    assert "wind" in wind.guide(language="en").url


def _write_3dp(path, variables) -> None:
    path.parent.mkdir(parents=True)
    epochs = cdfepoch.compute_epoch([[2009, 3, 9, 0, 0, s, 0] for s in (0, 3, 6)])
    with CDF(path) as writer:
        writer.write_var(
            {
                "Variable": "Epoch",
                "Data_Type": CDF.CDF_EPOCH,
                "Num_Elements": 1,
                "Rec_Vary": True,
                "Dim_Sizes": [],
            },
            var_data=np.asarray(epochs),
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
                var_attrs={"DEPEND_0": "Epoch", "FILLVAL": fill},
            )


def test_wind_3dp_ion_and_electron_moments_with_valid_flag(tmp_path) -> None:
    store = spn.Store(tmp_path)
    pm = {
        "P_DENS": (CDF.CDF_FLOAT, [5, -1e31, 6], -1e31),
        "P_VELS": (CDF.CDF_FLOAT, [[-400, 0, 0], [-410, 1, 0], [-420, 2, 0]], -1e31),
        "P_TEMP": (CDF.CDF_FLOAT, [10, 11, 12], -1e31),
        "A_DENS": (CDF.CDF_FLOAT, [0.2, 0.3, 0.4], -1e31),
        "A_VELS": (CDF.CDF_FLOAT, [[-400, 0, 0]] * 3, -1e31),
        "A_TEMP": (CDF.CDF_FLOAT, [40, 41, 42], -1e31),
        "VALID": (CDF.CDF_INT2, [1, 0, 1], -32768),
    }
    elm2 = {
        "SC_POT": (CDF.CDF_FLOAT, [5, 6, -1e31], -1e31),
        "DENSITY": (CDF.CDF_FLOAT, [5, 6, 7], -1e31),
        "VELOCITY": (CDF.CDF_FLOAT, [[-390, 0, 0]] * 3, -1e31),
        "AVGTEMP": (CDF.CDF_FLOAT, [12, 13, 14], -1e31),
        "VTHERMAL": (CDF.CDF_FLOAT, [2000, 2100, 2200], -1e31),
        "VALID": (CDF.CDF_INT2, [1, 1, -32768], -32768),
    }
    _write_3dp(
        store.raw_path("wind", "nasa-spdf", "3dp", "3dp_pm", "2009", "wi_pm_3dp_20090309_v05.cdf"),
        pm,
    )
    elm2_path = store.raw_path(
        "wind", "nasa-spdf", "3dp", "3dp_elm2", "2009", "wi_elm2_3dp_20090309_v02.cdf"
    )
    _write_3dp(elm2_path, elm2)
    wind = spn.Wind(store=store, time=spn.day("2009-03-09"), download="never")

    density = wind.pm.proton_density.load(missing="error")
    np.testing.assert_allclose(density.xr, [5, np.nan, 6])
    np.testing.assert_array_equal(density.xr.data_quality, [1, 0, 1])
    assert density.xr.attrs["dataset_id"] == "WI_PM_3DP"
    for name, cdf_name in [
        ("proton_velocity", "P_VELS"),
        ("proton_temperature", "P_TEMP"),
        ("alpha_density", "A_DENS"),
        ("alpha_velocity", "A_VELS"),
        ("alpha_temperature", "A_TEMP"),
    ]:
        result = getattr(wind.pm, name).load(missing="error")
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, pm[cdf_name][1])

    potential = wind.elm2.spacecraft_potential.load(missing="error")
    assert potential.files == (elm2_path,)
    assert potential.xr.attrs["units"] == "V"
    np.testing.assert_allclose(potential.xr, [5, 6, np.nan])
    np.testing.assert_array_equal(potential.xr.data_quality, [1, 1, np.nan])
    for name, cdf_name in [
        ("electron_density", "DENSITY"),
        ("electron_velocity", "VELOCITY"),
        ("electron_temperature", "AVGTEMP"),
        ("electron_thermal_speed", "VTHERMAL"),
    ]:
        result = getattr(wind.elm2, name).load(missing="error")
        assert result.xr.attrs["source_variable"] == cdf_name
        np.testing.assert_allclose(result.xr, elm2[cdf_name][1])
    assert wind.elm2.electron_velocity.load().xr.attrs["frame"] == "GSE"


def test_wind_3dp_plan_relies_on_the_archive_listing(tmp_path) -> None:
    wind = spn.Wind(store=spn.Store(tmp_path), download="never")
    potential = wind.elm2.spacecraft_potential
    plan = potential.plan(spn.day("1994-11-01"))
    assert [item.provider_path for item in plan.files] == [
        "3dp/3dp_elm2/1994/wi_elm2_3dp_19941101_v*.cdf"
    ]
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/wind/3dp/3dp_elm2/1994/",
    )
    empty = potential.load(spn.day("1994-11-01"))
    assert [unit.reason for unit in empty.missing] == ["not_downloaded"]
    assert empty.xr.data_quality.shape == (0,)
    assert "coverage: see plan()" in potential.info().lines
    assert potential.schema().quality == "data_quality"
    assert "VALID" in potential.guide(language="en").markdown


@pytest.mark.network
def test_real_spdf_wind_3dp_and_offline_replay(tmp_path) -> None:
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    time = spn.period("2009-03-09", "2009-03-09T00:10")
    wind = spn.Wind(store=store, time=time, download="missing")
    for instrument in (wind.pm, wind.elm2):
        for name, variable in instrument.variables().items():
            acquired = variable.load(missing="error")
            assert acquired.xr.sizes["time"] > 0, name
            assert acquired.xr.identical(variable.load(download="never").xr), name
    assert np.isfinite(wind.elm2.spacecraft_potential.load(download="never").xr).any()
