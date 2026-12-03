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
    }
    assert "wind" in wind.guide(language="en").url
