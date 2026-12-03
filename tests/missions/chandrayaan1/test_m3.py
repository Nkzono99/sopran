from __future__ import annotations

import numpy as np

import sopran as spn


def test_m3_time_selection_keeps_native_lines_and_locations_aligned(tmp_path) -> None:
    reflectance = tmp_path / "product_RFL.img"
    location = tmp_path / "product_LOC.img"
    timing = tmp_path / "product_TIM.TAB"
    for path, bands, extra in (
        (reflectance, 2, "wavelength = {700, 800}\n"),
        (location, 3, ""),
    ):
        path.with_suffix(".hdr").write_text(
            "ENVI\nsamples = 2\nlines = 3\n"
            f"bands = {bands}\nheader offset = 0\nfile type = ENVI Standard\n"
            "data type = 4\ninterleave = bil\nbyte order = 0\n" + extra,
            encoding="ascii",
        )
        np.arange(3 * bands * 2, dtype="<f4").tofile(path)
    timing.write_text(
        "1 2008-11-18T22:26:02 2008 322\n"
        "2 2008-11-18T22:26:03 2008 322\n"
        "3 2008-11-18T22:26:01 2008 322\n",
        encoding="ascii",
    )
    time = spn.period("2008-11-18T22:26:01", "2008-11-18T22:26:03")
    data = spn.chandrayaan1.m3.read_product(
        reflectance, location, timing=timing, time=time, wavelength_nm=800
    )
    np.testing.assert_array_equal(data.line.values, [1, 3])
    np.testing.assert_array_equal(data.reflectance.values, [[[2, 3], [10, 11]]])
    np.testing.assert_array_equal(data.lon.values, [[0, 1], [12, 13]])
    assert data.time.values[1] == np.datetime64("2008-11-18T22:26:01")
    empty = spn.chandrayaan1.m3.read_product(
        reflectance, location, timing=timing, time=spn.day("2008-11-19")
    )
    assert empty.reflectance.shape == (2, 0, 2)
