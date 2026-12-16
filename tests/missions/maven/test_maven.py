from __future__ import annotations

from email.message import Message
from io import BytesIO

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive

_TT2000 = 33
_FLOAT = 21
_UINT1 = 11
_FILL = -1.0e31


def _tt2000(*times: tuple[int, ...]) -> np.ndarray:
    from cdflib import cdfepoch

    return np.asarray(cdfepoch.compute_tt2000([list(time) for time in times]), dtype=np.int64)


def _write_cdf(path, variables) -> None:
    from cdflib.cdfwrite import CDF as CdfWriter

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = CdfWriter(str(path), cdf_spec={"Compressed": False})
    for name, (data_type, values, attrs, record_varying) in variables.items():
        array = np.asarray(values)
        writer.write_var(
            {
                "Variable": name,
                "Data_Type": data_type,
                "Num_Elements": 1,
                "Rec_Vary": record_varying,
                "Dim_Sizes": list(array.shape[1:] if record_varying else array.shape),
            },
            var_attrs=attrs,
            var_data=array,
        )
    writer.close()


def _raw(store: spn.Store, *parts: str):
    return store.raw_path("maven", "nasa-spdf", *parts)


def _write_mag_day(store: spn.Store, name: str = "mvn_mag_l2-sunstate-1sec_20150308_v01_r01.cdf"):
    path = _raw(store, "mag", "l2", "sunstate-1sec", "cdfs", "2015", "03", name)
    epoch = _tt2000((2015, 3, 8, 0, 0, 0, 0), (2015, 3, 8, 0, 0, 1, 0), (2015, 3, 8, 0, 0, 2, 0))
    _write_cdf(
        path,
        {
            "epoch": (_TT2000, epoch, {}, True),
            "OB_B": (
                _FLOAT,
                [[1.0, 2.0, 3.0], [_FILL, _FILL, _FILL], [4.0, 5.0, 6.0]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
            "POSN": (
                _FLOAT,
                [[4000.0, 0.0, 0.0], [4001.0, 1.0, 0.0], [4002.0, 2.0, 0.0]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
        },
    )
    return path


def _write_swia_moments(store: spn.Store) -> None:
    epoch = _tt2000((2015, 3, 8, 1, 0, 0, 0), (2015, 3, 8, 1, 0, 4, 0))
    _write_cdf(
        _raw(store, "swia", "l2", "onboardsvymom", "2015", "03")
        / "mvn_swi_l2_onboardsvymom_20150308_v01_r00.cdf",
        {
            "epoch": (_TT2000, epoch, {}, True),
            "density": (_FLOAT, [2.5, _FILL], {"DEPEND_0": "epoch", "FILLVAL": _FILL}, True),
            "velocity_mso": (
                _FLOAT,
                [[-400.0, 10.0, 0.0], [-390.0, 5.0, 1.0]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
            "temperature_mso": (
                _FLOAT,
                [[10.0, 12.0, 14.0], [11.0, 13.0, 15.0]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
            "quality_flag": (_FLOAT, [1.0, 0.0], {"DEPEND_0": "epoch"}, True),
        },
    )


def _write_swea_spectra(store: spn.Store) -> None:
    epoch = _tt2000((2015, 3, 8, 2, 0, 1, 0), (2015, 3, 8, 2, 0, 3, 0))
    _write_cdf(
        _raw(store, "swea", "l2", "svyspec", "2015", "03")
        / "mvn_swe_l2_svyspec_20150308_v04_r02.cdf",
        {
            "epoch": (_TT2000, epoch, {}, True),
            "diff_en_fluxes": (
                _FLOAT,
                [[1.0e6, 2.0e5, 3.0e4], [2.0e6, 3.0e5, _FILL]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
            "energy": (_FLOAT, [4000.0, 100.0, 3.0], {"FILLVAL": _FILL}, False),
            "quality": (_UINT1, [2, 0], {"DEPEND_0": "epoch"}, True),
        },
    )


def _write_swia_spectra(store: spn.Store) -> None:
    epoch = _tt2000((2015, 3, 8, 3, 0, 0, 0))
    _write_cdf(
        _raw(store, "swia", "l2", "onboardsvyspec", "2015", "03")
        / "mvn_swi_l2_onboardsvyspec_20150308_v01_r01.cdf",
        {
            "epoch": (_TT2000, epoch, {}, True),
            "spectra_diff_en_fluxes": (
                _FLOAT,
                [[5.0e7, 6.0e6]],
                {"DEPEND_0": "epoch", "FILLVAL": _FILL},
                True,
            ),
            "energy_spectra": (_FLOAT, [1000.0, 50.0], {}, False),
        },
    )


def test_maven_exposes_mag_swia_swea_endpoints_and_spdf_paths(tmp_path) -> None:
    maven = spn.Maven(store=spn.Store(tmp_path), download="never")
    time = spn.day("2015-03-08")

    assert set(maven.endpoints()) == {
        "mag.magnetic_field",
        "mag.position",
        "swia.ion_density",
        "swia.ion_velocity",
        "swia.ion_temperature",
        "swia.ion_energy_flux",
        "swea.electron_energy_flux",
    }
    paths = {
        name: endpoint.plan(time).files[0].provider_path
        for name, endpoint in maven.endpoints().items()
    }
    assert paths["mag.magnetic_field"] == (
        "mag/l2/sunstate-1sec/cdfs/2015/03/mvn_mag_l2-sunstate-1sec_20150308_v*_r*.cdf"
    )
    assert paths["swia.ion_density"] == (
        "swia/l2/onboardsvymom/2015/03/mvn_swi_l2_onboardsvymom_20150308_v*_r*.cdf"
    )
    assert paths["swia.ion_energy_flux"] == (
        "swia/l2/onboardsvyspec/2015/03/mvn_swi_l2_onboardsvyspec_20150308_v*_r*.cdf"
    )
    assert paths["swea.electron_energy_flux"] == (
        "swea/l2/svyspec/2015/03/mvn_swe_l2_svyspec_20150308_v*_r*.cdf"
    )
    plan = maven.swea.electron_energy_flux.plan(time)
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/maven/swea/l2/svyspec/2015/03/",
    )


def test_maven_mag_reads_tt2000_field_and_position_from_mars(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_mag_day(store)
    view = spn.Project(tmp_path, store=store).view(time=spn.day("2015-03-08"), download="never")

    field = view.maven.mag.magnetic_field.load(missing="error")
    array = field.to_xarray()
    assert array.shape == (3, 3)
    assert array.attrs["frame"] == "MSO"
    assert array.time.values[0] == np.datetime64("2015-03-08T00:00:00")
    np.testing.assert_array_equal(array.values[0], [1.0, 2.0, 3.0])
    assert np.isnan(array.values[1]).all()
    assert field.availability is not None and field.availability.complete

    positions = view.maven.positions()
    assert (positions.frame, positions.origin, positions.name) == ("MSO", "MARS", "maven")
    np.testing.assert_allclose(positions.xyz_km[2], [4002.0, 2.0, 0.0])


def test_maven_swia_moments_keep_quality_flags_and_sample_start(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_swia_moments(store)
    maven = spn.Maven(store=store, download="never")
    time = spn.day("2015-03-08")

    density = maven.swia.ion_density.load(time).to_xarray()
    velocity = maven.swia.ion_velocity.load(time)
    temperature = maven.swia.ion_temperature.load(time).to_xarray()

    np.testing.assert_array_equal(density.values[:1], [2.5])
    assert np.isnan(density.values[1])
    np.testing.assert_array_equal(density.data_quality.values, [1.0, 0.0])
    assert density.attrs["time_reference"] == "interval_start"
    np.testing.assert_array_equal(velocity.to_xarray().sel(component="x").values, [-400.0, -390.0])
    assert velocity.schema.frame == "MSO" and velocity.schema.quality == "data_quality"
    assert temperature.shape == (2, 3)


def test_maven_spectra_carry_the_fixed_energy_table_per_record(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_swea_spectra(store)
    _write_swia_spectra(store)
    maven = spn.Maven(store=store, download="never")
    time = spn.day("2015-03-08")

    electrons = maven.swea.electron_energy_flux.load(time)
    array = electrons.to_xarray()
    assert array.dims == ("time", "energy_bin")
    assert array.energy.dims == ("time", "energy_bin")
    np.testing.assert_array_equal(array.energy.values, [[4000.0, 100.0, 3.0]] * 2)
    assert np.isnan(array.values[1, 2])
    np.testing.assert_array_equal(array.data_quality.values, [2, 0])
    assert array.attrs["time_reference"] == "interval_center"
    assert electrons.schema.log_scale and electrons.schema.default_yscale("energy") == "log"

    ions = maven.swia.ion_energy_flux.load(time).to_xarray()
    np.testing.assert_array_equal(ions.energy.values, [[1000.0, 50.0]])
    assert "data_quality" not in ions.coords


def test_maven_picks_the_newest_version_and_revision(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    for name in (
        "mvn_mag_l2-sunstate-1sec_20150308_v01_r09.cdf",
        "mvn_mag_l2-sunstate-1sec_20150308_v02_r01.cdf",
    ):
        path = _raw(store, "mag", "l2", "sunstate-1sec", "cdfs", "2015", "03", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old")
    newest = _write_mag_day(store, "mvn_mag_l2-sunstate-1sec_20150308_v02_r10.cdf")

    loaded = spn.Maven(store=store, download="never").mag.magnetic_field.load(spn.day("2015-03-08"))

    assert loaded.files == (newest,)


def test_maven_plan_and_missing_reasons_without_network(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    maven = spn.Maven(store=spn.Store(tmp_path), download="never")
    time = spn.period("2014-10-09", "2014-10-11")

    plan = maven.mag.magnetic_field.plan(time)
    field = maven.mag.magnetic_field.load(time)

    assert plan.dataset_id == "maven.mag.magnetic_field"
    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert [unit.reason for unit in field.missing] == ["outside_coverage", "not_downloaded"]
    assert field.to_xarray().shape == (0, 3)
    assert maven.swea.electron_energy_flux.load(time).to_xarray().shape == (0, 0)
    with pytest.warns(UserWarning, match="MVN_MAG_L2-SUNSTATE-1SEC"):
        maven.mag.magnetic_field.load(time, missing="warn")
    with pytest.raises(spn.DatasetNotFoundError, match="mvn_mag_l2-sunstate-1sec_20141010"):
        maven.mag.magnetic_field.load(time, missing="error")
    with pytest.raises(ValueError, match="maven.swia.ion_density requires a time range"):
        maven.swia.ion_density.load()


def test_maven_file_without_records_in_the_window_is_reported(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_swia_moments(store)
    result = spn.Maven(store=store, download="never").swia.ion_density.load(
        spn.period("2015-03-08T05:00", "2015-03-08T06:00")
    )

    assert [unit.reason for unit in result.missing] == ["no_records"]
    assert result.to_xarray().shape == (0,)


class _Response(BytesIO):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.headers = Message()
        self.headers["Content-Length"] = str(len(payload))

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def test_maven_downloads_the_newest_listed_file_into_month_folders(tmp_path, monkeypatch) -> None:
    source = spn.Store(tmp_path / "source")
    cdf_bytes = _write_mag_day(source).read_bytes()
    listing = (
        b'<a href="mvn_mag_l2-sunstate-1sec_20150308_v01_r01.cdf">r1</a>'
        b'<a href="mvn_mag_l2-sunstate-1sec_20150308_v01_r02.cdf">r2</a>'
        b'<a href="mvn_mag_l2-sunstate-1sec_20150309_v01_r05.cdf">next day</a>'
    )
    urls: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> _Response:
        urls.append(url)
        return _Response(listing if url.endswith("/") else cdf_bytes)

    monkeypatch.setattr(archive, "urlopen", fake_urlopen)
    store = spn.Store(tmp_path / "store")
    loaded = spn.Maven(store=store).mag.magnetic_field.load(spn.day("2015-03-08"))

    base = "https://spdf.gsfc.nasa.gov/pub/data/maven/mag/l2/sunstate-1sec/cdfs/2015/03/"
    assert urls == [base, base + "mvn_mag_l2-sunstate-1sec_20150308_v01_r02.cdf"]
    registered = store.raw_files(mission="maven", provider="nasa-spdf")
    assert registered["provider_path"].to_list() == [
        "mag/l2/sunstate-1sec/cdfs/2015/03/mvn_mag_l2-sunstate-1sec_20150308_v01_r02.cdf"
    ]
    assert loaded.to_xarray().shape == (3, 3)


def test_reading_maven_without_cdflib_names_the_maven_extra(tmp_path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "cdflib", None)
    store = spn.Store(tmp_path / "store")
    path = _raw(
        store,
        "swia",
        "l2",
        "onboardsvymom",
        "2015",
        "03",
        "mvn_swi_l2_onboardsvymom_20150308_v01_r00.cdf",
    )
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a cdf")
    with pytest.raises(spn.BackendError, match=r"sopran\[maven\]"):
        spn.Maven(store=store, download="never").swia.ion_density.load(spn.day("2015-03-08"))


def test_maven_guides_and_top_level_load(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_swea_spectra(store)
    maven = spn.Maven()

    assert maven.guide().url == "https://nkzono99.github.io/sopran/data/maven/"
    assert maven.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/maven/"
    assert "| ion_velocity | time, component | km/s |" in maven.swia.guide().to_markdown()
    assert "view.maven.swea.electron_energy_flux" in maven.example().to_markdown()
    loaded = spn.load(
        "maven.swea.electron_energy_flux", spn.day("2015-03-08"), store=store, download="never"
    )
    assert loaded.to_xarray().shape == (2, 3)


@pytest.mark.network
def test_real_spdf_maven_files_load_and_replay_offline(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    time = spn.period("2015-03-08T04:00", "2015-03-08T04:10")
    maven = spn.Maven(store=store, download="missing")
    for endpoint in (
        maven.swia.ion_density,
        maven.swea.electron_energy_flux,
        maven.mag.magnetic_field,
    ):
        acquired = endpoint.load(time, missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(endpoint.load(time, download="never").xr)
