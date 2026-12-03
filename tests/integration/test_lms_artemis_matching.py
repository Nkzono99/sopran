import numpy as np
import pytest

import sopran as spn
from sopran.frames import moon_spice_kernels


@pytest.mark.network
def test_lms_and_artemis_match_in_lunar_coordinates(tmp_path):
    store = spn.Store(tmp_path)
    time = spn.period("2025-03-03T19:00", "2025-03-03T19:05")
    view = spn.Project(tmp_path, store=store).view(time=time, download="missing")
    lms = view.blue_ghost.lms.magnetic_field.load()
    probe = view.artemis.p1
    fgm = probe.fgm.magnetic_field.load(spn.period("2025-03-03T18:59:58", "2025-03-03T19:05:02"))
    positions = probe.positions(spn.period("2025-03-03T18:59", "2025-03-03T19:06"))
    result = spn.match(
        lms,
        fgm,
        tolerance="2s",
        reference_position=view.blue_ghost.landing_site,
        source_position=positions,
        context=spn.FrameContext(spice_kernels=moon_spice_kernels(store)),
    )
    assert len(result) == lms.to_xarray().sizes["time"] > 0
    assert result.matched.any()
    table = result.to_pandas()
    accepted = table[result.matched]
    assert (accepted.dt_seconds.abs() <= 2).all()
    assert (accepted.distance_km.between(18_000, 20_000)).all()
    np.testing.assert_allclose(
        accepted.dt_seconds,
        (accepted.source_time - accepted.reference_time).dt.total_seconds(),
    )
