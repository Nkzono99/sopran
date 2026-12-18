from __future__ import annotations

import numpy as np
import pytest
from cdflib import cdfepoch
from cdflib.cdfwrite import CDF

import sopran as spn


def write_product(path, seconds, variables):
    """Write a small daily CDF with a CDF_EPOCH ``Epoch`` and float variables."""

    path.parent.mkdir(parents=True, exist_ok=True)
    epochs = cdfepoch.compute_epoch([[1996, 3, 1, 0, *divmod(s, 60), 0] for s in seconds])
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


def test_mgf_reads_field_and_position_in_two_frames(tmp_path):
    store = spn.Store(tmp_path / "store")
    folder = store.raw_path("geotail", "nasa-spdf", "mgf", "edb3sec_mgf", "1996")
    variables = {
        "BGSE": [[1, 2, 3], [4, -1e31, 6], [7, 8, 9]],
        "BGSM": [[1, 2, 4], [4, 5, 7], [7, 8, 10]],
        "XYZGSE": [[-20, 1, 2]] * 3,
        "XYZGSM": [[-20, 1, 3]] * 3,
    }
    path = folder / "ge_edb3sec_mgf_19960301_v01.cdf"
    write_product(path, (0, 3, 6), variables)
    time = spn.period("1996-03-01", "1996-03-01T00:00:06")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")

    field = view.geotail.mgf.magnetic_field.load(missing="error")
    gsm = view.geotail.mgf.magnetic_field_gsm.load(missing="error")
    position = spn.load("geotail.mgf.spacecraft_position_gsm", time, store=store, download="never")

    assert field.files == (path,)
    np.testing.assert_allclose(field.xr, [[1, 2, 3], [4, np.nan, 6]])
    assert (field.xr.attrs["frame"], gsm.xr.attrs["frame"]) == ("GSE", "GSM")
    assert "time_reference" not in field.xr.attrs
    assert "data_quality" not in field.xr.coords
    np.testing.assert_allclose(gsm.xr[:, 2], [4, 7])
    assert position.xr.attrs["units"] == "Re"
    np.testing.assert_allclose(position.xr[:, 0], [-20, -20])


def test_swa_and_hpa_moments(tmp_path):
    store = spn.Store(tmp_path / "store")
    swa_folder = store.raw_path("geotail", "nasa-spdf", "cpi", "cpi_h0", "1996")
    swa = {"SW_P_Den": [5, 6], "SW_Vc": [[-400, 0, 0], [-410, 5, 0]], "SW_T": [1e5, 2e5]}
    write_product(swa_folder / "ge_h0_cpi_19960301_v06.cdf", (0, 48), swa)
    hpa_folder = store.raw_path("geotail", "nasa-spdf", "cpi", "cpi_hpamom", "1996")
    hpa = {
        "Density_i": [0.3, 0.2],
        "Velocity_i": [[100, 0, 0], [-50, 10, 0]],
        "Temp_i": [5e7, 6e7],
        "Density_e": [0.3, -1e31],
        "Temp_e": [1e7, 2e7],
    }
    # The provider names these files in mixed case.
    hpa_path = hpa_folder / "ge_HPAmom_cpi_19960301_v01.cdf"
    write_product(hpa_path, (0, 72), hpa)
    geotail = spn.Geotail(store=store, time=spn.day("1996-03-01"), download="never")

    for name, cdf_name, units in [
        ("ion_density", "SW_P_Den", "cm^-3"),
        ("velocity", "SW_Vc", "km/s"),
        ("ion_temperature", "SW_T", "K"),
    ]:
        result = getattr(geotail.swa, name).load(missing="error")
        assert result.xr.attrs["units"] == units
        assert result.xr.attrs["source_variable"] == cdf_name
        assert result.xr.attrs["dataset_id"] == "GE_H0_CPI"
        np.testing.assert_allclose(result.xr, swa[cdf_name])

    electrons = geotail.hpa.electron_density.load(missing="error")
    assert electrons.files == (hpa_path,)
    assert electrons.xr.attrs["dataset_id"] == "GE_HPAMOM_CPI"
    assert electrons.xr.attrs["time_reference"] == "interval_center"
    np.testing.assert_allclose(electrons.xr, [0.3, np.nan])
    for name, cdf_name in [
        ("ion_density", "Density_i"),
        ("ion_velocity", "Velocity_i"),
        ("ion_temperature", "Temp_i"),
        ("electron_temperature", "Temp_e"),
    ]:
        np.testing.assert_allclose(getattr(geotail.hpa, name).load().xr, hpa[cdf_name])


def test_missing_days_plan_and_coverage_offline(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    geotail = spn.Geotail(store=store, download="never")
    density = geotail.hpa.ion_density

    with pytest.warns(UserWarning, match="GE_HPAMOM_CPI"):
        empty = density.load(spn.day("1996-03-01"), missing="warn")
    assert empty.xr.shape == (0,)
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        ("not_downloaded", "cpi/cpi_hpamom/1996/ge_HPAmom_cpi_19960301_v*.cdf")
    ]
    plan = geotail.mgf.magnetic_field.plan(spn.period("1993-08-31", "1993-09-02"))
    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/geotail/mgf/edb3sec_mgf/1993/",
    )
    assert set(geotail.endpoints()) == {
        "mgf.magnetic_field",
        "mgf.magnetic_field_gsm",
        "mgf.spacecraft_position",
        "mgf.spacecraft_position_gsm",
        "swa.ion_density",
        "swa.velocity",
        "swa.ion_temperature",
        "hpa.ion_density",
        "hpa.ion_velocity",
        "hpa.ion_temperature",
        "hpa.electron_density",
        "hpa.electron_temperature",
    }
    schema = geotail.mgf.magnetic_field.schema()
    assert (schema.time_reference, schema.integration_seconds, schema.quality) == (None, 3.0, None)
    assert geotail.guide(language="ja").url == "https://nkzono99.github.io/sopran/data/geotail/"
    assert "Bz" in geotail.mgf.guide(language="en").markdown


@pytest.mark.network
def test_real_spdf_geotail_and_offline_replay(tmp_path):
    store = spn.Store(tmp_path / "local", shared_raw_root=tmp_path / "shared")
    time = spn.period("1996-03-01", "1996-03-01T01:00")
    mission = spn.Geotail(store=store, time=time, download="missing")
    for instrument in (mission.mgf, mission.swa, mission.hpa):
        for name, variable in instrument.variables().items():
            acquired = variable.load(missing="warn")
            assert acquired.xr.identical(variable.load(download="never").xr), name
    assert np.isfinite(mission.mgf.magnetic_field.load(download="never").xr).any()
    assert np.isfinite(mission.hpa.ion_density.load(download="never").xr).any()
