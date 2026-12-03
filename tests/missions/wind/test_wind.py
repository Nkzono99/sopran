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
