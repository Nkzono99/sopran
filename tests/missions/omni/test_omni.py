import subprocess
import sys
from fnmatch import fnmatch
from io import BytesIO
from urllib.error import HTTPError

import numpy as np
import pandas as pd
import pytest

import sopran as spn
from sopran.core import archive
from sopran.core.errors import DatasetNotFoundError, DownloadError
from sopran.core.raw_layout import apply_raw_migration, plan_raw_migration
from sopran.core.store import SYNC_EXCLUDES, TEMP_MARKER
from sopran.missions.omni import hourly


def test_import_without_optional_xarray():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.modules['xarray'] = None; import sopran; assert sopran.Omni",
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def record(year=2008, doy=1, hour=0, *, fill_pressure=False):
    values = [0.0] * 55
    for _, (column, fill, _, _, _) in hourly._COLUMNS.items():
        values[column - 1] = fill
    values[:3] = [year, doy, hour]
    for column, value in {
        9: 8.0,
        13: 3.0,
        14: 4.0,
        15: 0.0,
        16: 2.0,
        17: -3.0,
        23: 123456.0,
        24: 5.0,
        25: 400.0,
        29: 1.37,
        39: 17,
        41: -25,
    }.items():
        values[column - 1] = value
    if fill_pressure:
        values[28] = 99.99
    return " ".join(map(str, values)) + "\n"


def hourly_path(store, year):
    return store.raw_path("omni", "nasa-spdf", "low_res_omni", f"omni2_{year}.dat")


def cached(store, year, text):
    path = hourly_path(store, year)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class Response(BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def test_reader_units_fill_values_and_scalar_vector_difference(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record() + record(hour=1, fill_pressure=True))
    data = spn.Omni(store=store, download="never").load("2008-01-01")
    assert data.pressure.schema.units == "nPa"
    assert data.magnetic_field.schema.frame == "GSE"
    assert data["bz_gsm"].schema.frame == "GSM"
    frame = data.to_dataframe()
    assert frame.shape == (2, len(hourly._COLUMNS))
    assert frame.kp.iloc[0] == pytest.approx(1.7)
    assert frame.dst.iloc[0] == -25
    assert frame.pressure.iloc[0] == 1.37 and np.isnan(frame.pressure.iloc[1])
    assert frame.ae.isna().all()
    assert frame.b_magnitude.iloc[0] == 8
    assert np.linalg.norm(data.magnetic_field.to_xarray().values[0]) == 5
    assert frame.attrs["units"]["density"] == "cm^-3"


@pytest.mark.parametrize(
    "text",
    [
        record(year=2007, doy=366),
        record(doy=0),
        record(hour=24),
        record(hour=0.5),
        record() + record(),
        record(hour=2) + record(hour=1),
    ],
)
def test_bad_timestamps_rejected(tmp_path, text):
    path = tmp_path / "bad.dat"
    path.write_text(text)
    with pytest.raises(ValueError):
        hourly.read_omni_hourly(path)


def test_leap_year_cross_year_half_open_and_timezone(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record(doy=366, hour=23))
    cached(store, 2009, record(year=2009) + record(year=2009, hour=1))
    client = spn.Omni(store=store, download="never")
    data = client.load("2009-01-01T08:00:00+09:00", "2009-01-01T10:00:00+09:00")
    assert len(data.files) == 2
    assert list(data.to_dataframe().index.hour) == [23, 0]
    assert len(client.load(spn.day("2008-12-31")).files) == 1


def test_match_containing_hours_preserves_missing_order_duplicates(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record() + record(hour=2, fill_pressure=True))
    result = spn.Omni(store=store, download="never").at(
        ["2008-01-01T02:20Z", "2008-01-01T00:59Z", "2008-01-01T01:00Z", "2008-01-01T00:59Z"]
    )
    assert list(result.index.hour) == [2, 0, 1, 0]
    assert np.isnan(result.pressure.iloc[0]) and np.isnan(result.pressure.iloc[2])
    assert result.pressure.iloc[1] == result.pressure.iloc[3] == 1.37
    assert pd.isna(result.source_time.iloc[2])
    assert result.source_time.iloc[0] == pd.Timestamp("2008-01-01T02:00Z")
    assert result.attrs["resolution_seconds"] == 3600


def test_download_cache_and_manifest(tmp_path, monkeypatch):
    calls = []

    def fetch(url, *, timeout):
        calls.append(url)
        assert timeout == 90
        return Response(record().encode())

    monkeypatch.setattr(archive, "urlopen", fetch)
    store = spn.Store(tmp_path)
    client = spn.Omni(store=store, download="missing")
    first = client.load("2008-01-01")
    second = client.load("2008-01-01")
    assert first.files == second.files and len(calls) == 1
    assert store.raw_file(first.files[0]).verify_checksum()
    client.load("2008-01-01", download="always")
    assert len(calls) == 2


@pytest.mark.parametrize("failure", ["http", "timeout", "short", "html", "wrong_year", "short_row"])
def test_failed_refresh_preserves_existing_file(tmp_path, monkeypatch, failure):
    store = spn.Store(tmp_path)
    path = cached(store, 2008, record())
    original = path.read_bytes()

    def fetch(url, **kwargs):
        if failure == "http":
            raise HTTPError(url, 503, "unavailable", {}, None)
        if failure == "timeout":
            raise TimeoutError("connection timed out")
        result = Response(
            (
                "<html>error</html>"
                if failure == "html"
                else record(year=2009)
                if failure == "wrong_year"
                else record()
            ).encode()
        )
        if failure == "short":
            result.headers["Content-Length"] = "100000"
        if failure == "short_row":
            result = Response((record() + "2008 1 1 0\n").encode())
        return result

    monkeypatch.setattr(archive, "urlopen", fetch)
    expected = (
        pytest.raises(DownloadError, match="omni.hourly 2008: .*omni2_2008.dat")
        if failure in {"http", "timeout", "short"}
        else pytest.raises(ValueError)
    )
    with expected:
        spn.Omni(store=store, download="always").load("2008-01-01")
    assert path.read_bytes() == original
    assert sorted(p.name for p in path.parent.iterdir()) == ["omni2_2008.dat"]


def test_download_writes_temporary_files_that_sync_excludes(tmp_path, monkeypatch):
    store = spn.Store(tmp_path)
    seen = []

    def fetch(url, **kwargs):
        seen.extend(p.name for p in hourly_path(store, 2008).parent.iterdir())
        return Response(record().encode())

    monkeypatch.setattr(archive, "urlopen", fetch)
    spn.Omni(store=store, download="missing").load("2008-01-01")
    assert len(seen) == 1 and TEMP_MARKER in seen[0]
    assert fnmatch(seen[0], SYNC_EXCLUDES[0])


def test_no_network_empty_targets_offline_and_wrong_cached_year(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Must not access the network")

    monkeypatch.setattr(archive, "urlopen", fail)
    client = spn.Omni(store=spn.Store(tmp_path), download="never")
    assert client.at([]).empty
    with pytest.raises(ValueError, match="NaT"):
        client.at([pd.NaT])
    empty = client.load("2008-01-01")
    assert empty.files == () and empty.to_dataframe().empty
    assert [(unit.reason, unit.provider_path) for unit in empty.missing] == [
        ("not_downloaded", "low_res_omni/omni2_2008.dat")
    ]
    assert client.pressure.load("2008-01-01").missing == empty.missing
    with pytest.warns(UserWarning, match="download='missing'"):
        client.load("2008-01-01", missing="warn")
    with pytest.raises(DatasetNotFoundError, match="omni2_2008.dat"):
        client.load("2008-01-01", missing="error")
    assert client.at(["2008-01-01T00:30Z"]).pressure.isna().all()
    cached(client.store, 2008, record(year=2009))
    with pytest.raises(ValueError, match="expected year"):
        client.load("2008-01-01")


def test_typed_shortcuts_view_binding_and_plot(tmp_path, monkeypatch):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SOPRAN_CONFIG", str(tmp_path / "none.toml"))
    store = spn.Store(tmp_path / "store")
    cached(store, 2008, record() + record(hour=1))
    with spn.config.using(store=store, download="never"):
        assert isinstance(spn.omni, spn.Omni)
        assert spn.omni.load("2008-01-01").pressure.schema.units == "nPa"
        bound = spn.view(time=spn.day("2008-01-01")).omni
        assert bound.pressure.load().to_xarray().sizes["time"] == 2
        result = bound.pressure.plot()
        assert "nPa" in result.fig.axes[0].get_ylabel()
        plt.close(result.fig)
        result = bound.magnetic_field.plot()
        assert len(result.fig.axes[0].lines) == 3
        plt.close(result.fig)
        assert spn.Project(tmp_path, store=store).omni.download == "never"
        with pytest.raises(ValueError, match="time range"):
            spn.omni.load()


def test_invalid_variable_and_policy(tmp_path):
    client = spn.Omni(store=spn.Store(tmp_path), download="never")
    with pytest.raises(KeyError):
        client.variable("unknown")
    with pytest.raises(ValueError):
        spn.Omni(download="bogus")
    with pytest.raises(ValueError):
        spn.Omni(timeout_seconds=float("inf"))


def test_provider_404_is_not_in_archive(tmp_path, monkeypatch):
    def fetch(url, **kwargs):
        raise HTTPError(url, 404, "missing", {}, None)

    monkeypatch.setattr(archive, "urlopen", fetch)
    data = spn.Omni(store=spn.Store(tmp_path), download="missing").load("2030-01-01")
    assert [unit.reason for unit in data.missing] == ["not_in_archive"]


def test_plan_lists_yearly_files_without_network(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    store = spn.Store(tmp_path)
    cached(store, 2008, record())
    plan = spn.Omni(store=store, download="never").pressure.plan(
        spn.period("1962-12-31", "2009-01-02")
    )
    assert isinstance(plan, spn.LoadPlan) and plan.dataset_id == "omni.pressure"
    statuses = {item.provider_path: item.status for item in plan.files}
    assert statuses["low_res_omni/omni2_1962.dat"] == "unavailable"
    assert statuses["low_res_omni/omni2_2008.dat"] == "local"
    assert statuses["low_res_omni/omni2_2009.dat"] == "remote"
    assert plan.files[-1].url == hourly.BASE_URL + "omni2_2009.dat"
    assert plan.files[1].raw_path == "raw/omni/nasa-spdf/low_res_omni/omni2_1963.dat"


def test_outside_coverage_and_no_records(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record() + record(hour=1))
    client = spn.Omni(store=store, download="never")
    early = client.load(spn.period("1962-12-31T23:00", "1963-01-01"))
    assert [unit.reason for unit in early.missing] == ["outside_coverage"]
    late = client.load(spn.period("2008-01-01T05:00", "2008-01-01T06:00"))
    assert late.files and late.to_dataframe().empty
    (unit,) = late.missing
    assert unit.reason == "no_records" and unit.time == late.time


def test_hourly_values_match_containing_hours(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record() + record(hour=1, fill_pressure=True))
    pressure = spn.Omni(store=store, download="never").pressure.load(spn.day("2008-01-01"))
    schema = pressure.schema
    assert (schema.time_reference, schema.integration_seconds, schema.time_scale) == (
        "interval_start",
        3600.0,
        "UTC",
    )
    result = spn.match(
        ["2008-01-01T00:59:59", "2008-01-01T01:30", "2008-01-01T03:00"],
        pressure,
        method="containing",
    )
    assert list(result.reasons) == ["matched", "missing_value", "no_sample"]
    assert result.columns["omni.pressure"][0] == 1.37


def test_legacy_raw_files_move_to_the_provider_layout(tmp_path):
    store = spn.Store(tmp_path)
    legacy_hourly = store.raw_path("omni", "omni2_2008.dat")
    legacy_hourly.parent.mkdir(parents=True)
    legacy_hourly.write_text(record())
    legacy_hro = store.raw_path("omni", "hro_1min", "2008", "omni_hro_1min_20080401_v01.cdf")
    legacy_hro.parent.mkdir(parents=True)
    legacy_hro.write_bytes(b"cdf")

    plan = plan_raw_migration(store.raw_path())

    assert {(move.source, move.target) for move in plan.moves} == {
        ("omni/omni2_2008.dat", "omni/nasa-spdf/low_res_omni/omni2_2008.dat"),
        (
            "omni/hro_1min/2008/omni_hro_1min_20080401_v01.cdf",
            "omni/nasa-spdf/omni_cdaweb/hro_1min/2008/omni_hro_1min_20080401_v01.cdf",
        ),
    }
    apply_raw_migration(plan, store_root=store.root)
    data = spn.Omni(store=store, download="never").load("2008-01-01", missing="error")
    assert data.files == (hourly_path(store, 2008),)
    record_ = store.raw_file(data.files[0])
    assert record_.verify_checksum()
    assert plan_raw_migration(store.raw_path()).empty


def test_relative_store_download(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(archive, "urlopen", lambda *a, **kw: Response(record().encode()))
    store = spn.Store("relative-data")
    data = spn.Omni(store=store, download="missing").load("2008-01-01")
    assert store.raw_file(data.files[0].relative_to(store.raw_path())).verify_checksum()


def test_match_mixed_timestamp_precision(tmp_path):
    store = spn.Store(tmp_path)
    cached(store, 2008, record())
    result = spn.Omni(store=store, download="never").at(
        [
            "2008-01-01T00:59Z",
            "2008-01-01T00:59:59Z",
            "2008-01-01T09:59:59+09:00",
            "2008-01-01T00:30:00",
        ]
    )
    assert result.pressure.eq(1.37).all()
    assert result.source_time.eq(pd.Timestamp("2008-01-01T00:00Z")).all()
