from __future__ import annotations

from zipfile import ZipFile

import numpy as np

import sopran as spn


def test_diviner_preserves_detector_units_and_packed_clock(tmp_path) -> None:
    path = tmp_path / "rdr.zip"
    with ZipFile(path, "w") as archive:
        rows = []
        for channel, tb in [(1, "0.012"), (3, "257.5"), (3, "-9999.0")]:
            row = ["0"] * 32
            row[0:2] = ['"03-Mar-2025"', '"00:00:01.059"']
            row[7] = "00000123.32768"
            row[17:19] = [str(channel), "1"]
            row[23] = tb
            row[25] = "180"
            rows.append(", ".join(row))
        archive.writestr("202503030000_RDR.TAB", "# Header\n" + "\n".join(rows) + "\n")
    region = spn.Region(lon=(170, 180), lat=(-5, 5), lon_domain="-180_180")
    data = spn.moon.diviner_rdr.read_product(path, region=region)
    np.testing.assert_array_equal(data.tb_units.values, ["1", "K", "K"])
    np.testing.assert_allclose(data.tb.values, [0.012, 257.5, np.nan])
    assert data.sclk.values[0] == "00000123.32768"
    assert data.time.values[0] == np.datetime64("2025-03-03T00:00:01.059")
    assert data.clat.attrs["frame"] == "MOON_ME"
    assert data.clon.attrs["positive"] == "east"
