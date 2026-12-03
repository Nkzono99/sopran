import numpy as np
from cdflib import cdfepoch, cdfwrite

import sopran as spn


def test_surface_spectrum_uses_receiver_axes_and_reports_gaps(tmp_path):
    view = spn.Project(tmp_path, store=spn.Store(tmp_path)).view(download="never")
    receiver = view.im1.rolses
    time = spn.period("2024-02-27T05:40:00", "2024-02-27T05:40:02")
    assert receiver.load(time, missing="empty").availability.reason_counts() == {
        "not_downloaded": 1
    }
    path = tmp_path / receiver.plan(time).files[1].raw_path
    path.parent.mkdir(parents=True)
    epoch = cdfepoch.compute_epoch([[2024, 2, 27, 5, 40, s, 0] for s in (0, 1, 2)])
    writer = cdfwrite.CDF(path)
    try:
        for name, values, dims, kind, varies, attrs in (
            ("Epoch", epoch, [], writer.CDF_EPOCH, True, {}),
            ("Frequency", [2.5, 5.0], [2], writer.CDF_DOUBLE, False, {}),
            ("A_antenna_status", [1], [], writer.CDF_DOUBLE, False, {}),
            (
                "AL_PSD",
                [[0.0, -999.0], [2.0, 3.0], [4.0, 5.0]],
                [2],
                writer.CDF_DOUBLE,
                True,
                {"DEPEND_0": "Epoch", "DEPEND_1": "Frequency", "FILLVAL": -999.0},
            ),
        ):
            writer.write_var(
                {
                    "Variable": name,
                    "Data_Type": kind,
                    "Num_Elements": 1,
                    "Rec_Vary": varies,
                    "Dim_Sizes": dims,
                },
                var_data=np.asarray(values),
                var_attrs=attrs,
            )
    finally:
        writer.close()
    result = receiver.load(time)
    assert result.availability.complete
    data = result.to_xarray()
    np.testing.assert_array_equal(data.values, [[0, np.nan], [2, 3]])
    np.testing.assert_array_equal(data.frequency.values, [2.5, 5.0])
    assert data.frequency.attrs["units"] == "kHz"
    assert data.antenna_status.item() == 1
    assert receiver.load(spn.day("2024-03-01"), missing="empty").missing[0].reason == "no_records"
