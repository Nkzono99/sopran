from __future__ import annotations

from email.message import Message
from io import BytesIO

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive

_TT2000 = 33
_UINT4 = 14
_FLOAT = 21
_FILL = -1.0e31
_FLAG_FILL = 4294967295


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
    return store.raw_path("mms", "nasa-spdf", *parts)


def _write_fgm_day(store: spn.Store, version: str = "v4.18.0", probe: str = "mms1"):
    name = f"{probe}_fgm_srvy_l2_20151016_{version}.cdf"
    path = _raw(store, probe, "fgm", "srvy", "l2", "2015", "10", name)
    epoch = _tt2000(
        (2015, 10, 16, 13, 0, 0, 0),
        (2015, 10, 16, 13, 0, 0, 125),
        (2015, 10, 16, 13, 0, 0, 250),
    )
    state = _tt2000((2015, 10, 16, 13, 0, 0, 0), (2015, 10, 16, 13, 0, 30, 0))
    _write_cdf(
        path,
        {
            "Epoch": (_TT2000, epoch, {}, True),
            "Epoch_state": (_TT2000, state, {}, True),
            f"{probe}_fgm_b_gse_srvy_l2": (
                _FLOAT,
                [[10.0, -5.0, 20.0, 22.9], [_FILL, _FILL, _FILL, _FILL], [11.0, -4.0, 21.0, 24.0]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{probe}_fgm_flag_srvy_l2": (
                _UINT4,
                [0, 0, 2],
                {"DEPEND_0": "Epoch", "FILLVAL": _FLAG_FILL},
                True,
            ),
            f"{probe}_fgm_r_gse_srvy_l2": (
                _FLOAT,
                [[60000.0, 20000.0, 5000.0, 63443.0], [60010.0, 20005.0, 5001.0, 63452.0]],
                {"DEPEND_0": "Epoch_state", "FILLVAL": _FILL},
                True,
            ),
        },
    )
    return path


def _write_fpi_segment(
    store: spn.Store,
    species: str,
    start: tuple[int, ...],
    *,
    version: str = "v3.3.0",
    probe: str = "mms1",
    density: tuple[float, float] = (12.0, _FILL),
):
    segment = "".join(f"{value:02d}" for value in start)
    name = f"{probe}_fpi_fast_l2_{species}-moms_20151016{segment}_{version}.cdf"
    path = _raw(store, probe, "fpi", "fast", "l2", f"{species}-moms", "2015", "10", name)
    hour, minute, second = start
    epoch = _tt2000(
        (2015, 10, 16, hour, minute, second, 0), (2015, 10, 16, hour, minute, second + 4, 500)
    )
    prefix = f"{probe}_{species}"
    _write_cdf(
        path,
        {
            "Epoch": (_TT2000, epoch, {}, True),
            f"{prefix}_numberdensity_fast": (
                _FLOAT,
                list(density),
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_bulkv_gse_fast": (
                _FLOAT,
                [[-300.0, 50.0, 10.0], [-310.0, 55.0, 12.0]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_temppara_fast": (
                _FLOAT,
                [400.0, 410.0],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_tempperp_fast": (
                _FLOAT,
                [350.0, 360.0],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_energyspectr_omni_fast": (
                _FLOAT,
                [[1.0e5, 2.0e6, 3.0e4], [1.5e5, _FILL, 2.5e4]],
                {"DEPEND_0": "Epoch", "DEPEND_1": f"{prefix}_energy_fast", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_energy_fast": (
                _FLOAT,
                [[10.0, 1000.0, 20000.0], [11.0, 1100.0, 21000.0]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            f"{prefix}_errorflags_fast": (
                _UINT4,
                [0, 16],
                {"DEPEND_0": "Epoch", "FILLVAL": _FLAG_FILL},
                True,
            ),
        },
    )
    return path


def test_mms_exposes_four_probes_and_spdf_paths(tmp_path) -> None:
    mms = spn.Mms(store=spn.Store(tmp_path), download="never")
    time = spn.day("2015-10-16")

    endpoints = mms.endpoints()
    assert len(endpoints) == 4 * 12
    assert {name.split(".", 1)[0] for name in endpoints} == {"mms1", "mms2", "mms3", "mms4"}
    assert set(name for name in endpoints if name.startswith("mms3.")) == {
        "mms3.fgm.magnetic_field",
        "mms3.fgm.position",
        *(
            f"mms3.fpi.{species}_{quantity}"
            for species in ("ion", "electron")
            for quantity in (
                "density",
                "velocity",
                "temperature_parallel",
                "temperature_perpendicular",
                "energy_flux",
            )
        ),
    }
    field_plan = mms.mms2.fgm.magnetic_field.plan(time)
    assert field_plan.dataset_id == "mms.mms2.fgm.magnetic_field"
    assert [item.provider_path for item in field_plan.files] == [
        "mms2/fgm/srvy/l2/2015/10/mms2_fgm_srvy_l2_20151016_v*.cdf"
    ]
    assert field_plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/mms/mms2/fgm/srvy/l2/2015/10/",
    )
    ion_plan = mms.mms4.fpi.electron_energy_flux.plan(time)
    assert [(item.provider_path, item.status) for item in ion_plan.files] == [
        (
            "mms4/fpi/fast/l2/des-moms/2015/10/mms4_fpi_fast_l2_des-moms_20151016??????_v*.cdf",
            "remote",
        )
    ]
    assert ion_plan.parameters["provider_dataset"] == "MMS4_FPI_FAST_L2_DES-MOMS"


def test_mms_fgm_field_keeps_flags_drops_magnitude_and_gives_gse_positions(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_fgm_day(store)
    view = spn.Project(tmp_path, store=store).view(time=spn.day("2015-10-16"), download="never")

    field = view.mms.mms1.fgm.magnetic_field.load(missing="error")
    array = field.to_xarray()
    assert array.shape == (3, 3)
    assert array.attrs["frame"] == "GSE"
    assert array.attrs["dataset_id"] == "MMS1_FGM_SRVY_L2"
    assert "time_reference" not in array.attrs
    np.testing.assert_array_equal(array.values[0], [10.0, -5.0, 20.0])
    assert np.isnan(array.values[1]).all()
    np.testing.assert_array_equal(array.data_quality.values, [0, 0, 2])
    assert array.time.values[1] == np.datetime64("2015-10-16T13:00:00.125")

    position = view.mms.mms1.fgm.position.load().to_xarray()
    assert position.shape == (2, 3) and position.attrs["origin"] == "EARTH"
    assert "data_quality" not in position.coords
    positions = view.mms.mms1.positions()
    assert (positions.frame, positions.origin, positions.name) == ("GSE", "EARTH", "mms.mms1")
    np.testing.assert_allclose(positions.xyz_km[1], [60010.0, 20005.0, 5001.0])


def test_mms_fpi_reads_day_segments_with_flags_and_per_record_energy(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    first = _write_fpi_segment(store, "dis", (0, 0, 0))
    second = _write_fpi_segment(store, "dis", (2, 0, 0), density=(14.0, 15.0))
    mms = spn.Mms(store=store, download="never")

    density = mms.mms1.fpi.ion_density.load(spn.day("2015-10-16"))
    array = density.to_xarray()
    assert density.files == (first, second)
    assert array.attrs["time_reference"] == "interval_start"
    np.testing.assert_array_equal(array.values[[0, 2, 3]], [12.0, 14.0, 15.0])
    assert np.isnan(array.values[1])
    np.testing.assert_array_equal(array.data_quality.values, [0, 16, 0, 16])

    later = mms.mms1.fpi.ion_density.load(spn.period("2015-10-16T02:00", "2015-10-16T03:00"))
    assert later.files == (second,)
    np.testing.assert_array_equal(later.to_xarray().values, [14.0, 15.0])

    window = spn.period("2015-10-16T00:00", "2015-10-16T01:00")
    plan = mms.mms1.fpi.ion_energy_flux.plan(window)
    assert [item.status for item in plan.files] == ["local"]
    assert plan.files[0].provider_path.endswith("dis-moms_20151016000000_v3.3.0.cdf")
    spectra = mms.mms1.fpi.ion_energy_flux.load(window)
    flux = spectra.to_xarray()
    assert flux.dims == ("time", "energy_bin")
    assert flux.energy.dims == ("time", "energy_bin")
    np.testing.assert_array_equal(flux.energy.values[1], [11.0, 1100.0, 21000.0])
    assert np.isnan(flux.values[1, 1])
    assert spectra.schema.units == "eV/(cm^2 s sr eV)"
    assert spectra.schema.log_scale and spectra.schema.default_yscale("energy") == "log"
    velocity = mms.mms1.fpi.ion_velocity.load(window).to_xarray()
    assert velocity.shape == (2, 3) and velocity.attrs["frame"] == "GSE"


def test_mms_fpi_electrons_come_from_des_files(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_fpi_segment(store, "des", (4, 0, 0), probe="mms3", density=(30.0, 31.0))
    mms = spn.Mms(store=store, download="never")
    time = spn.day("2015-10-16")

    electrons = mms.mms3.fpi.electron_density.load(time).to_xarray()
    np.testing.assert_array_equal(electrons.values, [30.0, 31.0])
    assert electrons.attrs["source_variable"] == "mms3_des_numberdensity_fast"
    parallel = mms.mms3.fpi.electron_temperature_parallel.load(time).to_xarray()
    np.testing.assert_array_equal(parallel.values, [400.0, 410.0])
    assert [unit.reason for unit in mms.mms3.fpi.ion_density.load(time).missing] == [
        "not_downloaded"
    ]


def test_mms_picks_the_newest_dotted_version(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_fgm_day(store, "v4.9.1")
    newest = _write_fgm_day(store, "v4.10.0")
    _write_fpi_segment(store, "dis", (0, 0, 0), version="v3.3.0")
    fpi_newest = _write_fpi_segment(store, "dis", (0, 0, 0), version="v3.4.0")
    mms = spn.Mms(store=store, download="never")
    time = spn.day("2015-10-16")

    assert mms.mms1.fgm.magnetic_field.load(time).files == (newest,)
    assert mms.mms1.fpi.ion_density.load(time).files == (fpi_newest,)


def test_mms_plan_and_missing_reasons_without_network(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    mms = spn.Mms(store=spn.Store(tmp_path), download="never")
    time = spn.period("2015-08-31", "2015-09-02")
    field = mms.mms1.fgm.magnetic_field

    plan = field.plan(time)
    loaded = field.load(time)

    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert [unit.reason for unit in loaded.missing] == ["outside_coverage", "not_downloaded"]
    assert loaded.to_xarray().shape == (0, 3)
    assert mms.mms1.fpi.ion_energy_flux.load(time).to_xarray().shape == (0, 0)
    assert [unit.reason for unit in mms.mms1.fpi.ion_density.load(time).missing] == [
        "not_downloaded",
        "not_downloaded",
    ]
    with pytest.warns(UserWarning, match="MMS1_FGM_SRVY_L2"):
        field.load(time, missing="warn")
    with pytest.raises(spn.DatasetNotFoundError, match="mms1_fgm_srvy_l2_20150901"):
        field.load(time, missing="error")
    with pytest.raises(ValueError, match="mms.mms1.fpi.ion_density requires a time range"):
        mms.mms1.fpi.ion_density.load()


def test_mms_days_without_records_in_the_window_are_reported(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_fgm_day(store)
    _write_fpi_segment(store, "dis", (2, 0, 0))
    mms = spn.Mms(store=store, download="never")
    early = spn.period("2015-10-16T00:00", "2015-10-16T01:00")

    field = mms.mms1.fgm.magnetic_field.load(early)
    ions = mms.mms1.fpi.ion_density.load(early)

    assert [unit.reason for unit in field.missing] == ["no_records"]
    assert field.to_xarray().shape == (0, 3)
    assert [unit.reason for unit in ions.missing] == ["no_records"]


class _Response(BytesIO):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.headers = Message()
        self.headers["Content-Length"] = str(len(payload))

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def test_mms_downloads_only_the_fpi_segments_in_the_window(tmp_path, monkeypatch) -> None:
    source = spn.Store(tmp_path / "source")
    cdf_bytes = _write_fpi_segment(source, "dis", (2, 0, 0)).read_bytes()
    listing = (
        b'<a href="mms1_fpi_fast_l2_dis-moms_20151016000000_v3.3.0.cdf">00</a>'
        b'<a href="mms1_fpi_fast_l2_dis-moms_20151016020000_v3.3.0.cdf">02 old</a>'
        b'<a href="mms1_fpi_fast_l2_dis-moms_20151016020000_v3.10.0.cdf">02 new</a>'
        b'<a href="mms1_fpi_fast_l2_dis-moms_20151016040000_v3.3.0.cdf">04</a>'
        b'<a href="mms1_fpi_fast_l2_dis-moms_20151017000000_v3.3.0.cdf">next day</a>'
    )
    urls: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> _Response:
        urls.append(url)
        return _Response(listing if url.endswith("/") else cdf_bytes)

    monkeypatch.setattr(archive, "urlopen", fake_urlopen)
    store = spn.Store(tmp_path / "store")
    loaded = spn.Mms(store=store).mms1.fpi.ion_density.load(
        spn.period("2015-10-16T02:30", "2015-10-16T03:00")
    )

    base = "https://spdf.gsfc.nasa.gov/pub/data/mms/mms1/fpi/fast/l2/dis-moms/2015/10/"
    assert urls == [base, base + "mms1_fpi_fast_l2_dis-moms_20151016020000_v3.10.0.cdf"]
    registered = store.raw_files(mission="mms", provider="nasa-spdf")
    assert registered["provider_path"].to_list() == [
        "mms1/fpi/fast/l2/dis-moms/2015/10/mms1_fpi_fast_l2_dis-moms_20151016020000_v3.10.0.cdf"
    ]
    assert [unit.reason for unit in loaded.missing] == ["no_records"]


def test_reading_mms_without_cdflib_names_the_mms_extra(tmp_path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "cdflib", None)
    store = spn.Store(tmp_path / "store")
    path = _raw(
        store, "mms1", "fgm", "srvy", "l2", "2015", "10", "mms1_fgm_srvy_l2_20151016_v4.18.0.cdf"
    )
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a cdf")
    with pytest.raises(spn.BackendError, match=r"sopran\[mms\]"):
        spn.Mms(store=store, download="never").mms1.fgm.magnetic_field.load(spn.day("2015-10-16"))


def test_mms_guides_and_top_level_load(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_fpi_segment(store, "dis", (0, 0, 0))
    mms = spn.Mms()

    assert mms.guide().url == "https://nkzono99.github.io/sopran/data/mms/"
    assert mms.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/mms/"
    assert "| ion_velocity | time, component | km/s |" in mms.mms1.fpi.guide().to_markdown()
    example = mms.mms2.fpi.ion_energy_flux.example().to_markdown()
    assert "view.mms.mms2.fpi.ion_energy_flux" in example
    assert 'data.spectrogram(y="energy")' in example
    loaded = spn.load(
        "mms.mms1.fpi.ion_energy_flux", spn.day("2015-10-16"), store=store, download="never"
    )
    assert loaded.to_xarray().shape == (2, 3)


@pytest.mark.network
def test_real_spdf_mms_files_load_and_replay_offline(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    time = spn.period("2015-10-16T13:00", "2015-10-16T13:10")
    mms = spn.Mms(store=store, download="missing")
    for endpoint in (
        mms.mms1.fgm.magnetic_field,
        mms.mms1.fpi.ion_energy_flux,
        mms.mms1.fpi.electron_density,
    ):
        acquired = endpoint.load(time, missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(endpoint.load(time, download="never").xr)
