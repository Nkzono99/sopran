from __future__ import annotations

import re

from sopran.core.archive import newest_version, versioned_name_pattern


def test_newest_version_compares_one_version_number() -> None:
    pattern = versioned_name_pattern("ac_h0_mfi_20080101", ".cdf")
    names = ["ac_h0_mfi_20080101_v09.cdf", "ac_h0_mfi_20080101_v10.cdf", "other_v99.cdf"]

    assert newest_version(names, pattern) == "ac_h0_mfi_20080101_v10.cdf"
    assert newest_version(["other_v99.cdf"], pattern) is None


def test_newest_version_compares_dotted_versions_numerically() -> None:
    pattern = re.compile(r"mms1_fgm_srvy_l2_20151016_v(\d+)\.(\d+)\.(\d+)\.cdf")
    names = [
        "mms1_fgm_srvy_l2_20151016_v4.9.1.cdf",
        "mms1_fgm_srvy_l2_20151016_v4.10.0.cdf",
        "mms1_fgm_srvy_l2_20151016_v3.99.99.cdf",
    ]

    assert newest_version(names, pattern) == "mms1_fgm_srvy_l2_20151016_v4.10.0.cdf"
