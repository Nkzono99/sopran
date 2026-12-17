from __future__ import annotations

from email.message import Message
from io import BytesIO

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive

_TT2000 = 33
_INT1 = 1
_UINT2 = 12
_FLOAT = 21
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
    return store.raw_path("psp", "nasa-spdf", *parts)


def _write_mag_day(store: spn.Store, name: str = "psp_fld_l2_mag_rtn_1min_20210429_v02.cdf"):
    path = _raw(store, "fields", "l2", "mag_rtn_1min", "2021", name)
    epoch = _tt2000((2021, 4, 29, 0, 0, 0, 0), (2021, 4, 29, 0, 1, 0, 0), (2021, 4, 29, 0, 2, 0, 0))
    _write_cdf(
        path,
        {
            "epoch_mag_RTN_1min": (_TT2000, epoch, {}, True),
            "psp_fld_l2_mag_RTN_1min": (
                _FLOAT,
                [[-80.0, 20.0, 5.0], [_FILL, _FILL, _FILL], [-75.0, 25.0, 0.0]],
                {"DEPEND_0": "epoch_mag_RTN_1min", "FILLVAL": _FILL},
                True,
            ),
        },
    )
    return path


def _write_spc_day(store: spn.Store) -> None:
    epoch = _tt2000((2021, 4, 29, 1, 0, 0, 0), (2021, 4, 29, 1, 0, 1, 0))
    _write_cdf(
        _raw(store, "sweap", "spc", "l3", "l3i", "2021") / "psp_swp_spc_l3i_20210429_v02.cdf",
        {
            "Epoch": (_TT2000, epoch, {}, True),
            "np_fit": (_FLOAT, [350.0, _FILL], {"DEPEND_0": "Epoch", "FILLVAL": _FILL}, True),
            "vp_fit_RTN": (
                _FLOAT,
                [[320.0, 40.0, -5.0], [310.0, 35.0, 2.0]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            "wp_fit": (_FLOAT, [60.0, 55.0], {"DEPEND_0": "Epoch", "FILLVAL": _FILL}, True),
            "sc_pos_HCI": (
                _FLOAT,
                [[1.2e7, 3.0e6, 1.0e5], [1.2e7, 3.1e6, 1.0e5]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            "general_flag": (_INT1, [0, 1], {"DEPEND_0": "Epoch", "FILLVAL": -128}, True),
        },
    )


def _write_spi_day(store: spn.Store) -> None:
    epoch = _tt2000((2021, 4, 29, 2, 0, 0, 0), (2021, 4, 29, 2, 0, 7, 0))
    _write_cdf(
        _raw(store, "sweap", "spi", "l3", "spi_sf00_l3_mom", "2021")
        / "psp_swp_spi_sf00_l3_mom_20210429_v04.cdf",
        {
            "Epoch": (_TT2000, epoch, {}, True),
            "DENS": (_FLOAT, [300.0, 280.0], {"DEPEND_0": "Epoch"}, True),
            "VEL_RTN_SUN": (
                _FLOAT,
                [[330.0, 30.0, 0.0], [325.0, 28.0, 1.0]],
                {"DEPEND_0": "Epoch"},
                True,
            ),
            "TEMP": (_FLOAT, [40.0, 42.0], {"DEPEND_0": "Epoch"}, True),
            "EFLUX_VS_ENERGY": (
                _FLOAT,
                [[1.0e8, 2.0e9, 3.0e7], [1.5e8, 2.5e9, _FILL]],
                {"DEPEND_0": "Epoch", "FILLVAL": _FILL},
                True,
            ),
            "ENERGY_VALS": (
                _FLOAT,
                [[5000.0, 1000.0, 200.0], [5100.0, 1010.0, 205.0]],
                {"DEPEND_0": "Epoch"},
                True,
            ),
            "QUALITY_FLAG": (_UINT2, [0, 4], {"DEPEND_0": "Epoch", "FILLVAL": 65535}, True),
        },
    )


def test_psp_exposes_fields_spc_spi_endpoints_and_spdf_paths(tmp_path) -> None:
    psp = spn.Psp(store=spn.Store(tmp_path), download="never")
    time = spn.day("2021-04-29")

    assert set(psp.endpoints()) == {
        "fields.magnetic_field",
        "spc.proton_density",
        "spc.proton_velocity",
        "spc.proton_thermal_speed",
        "spc.position",
        "spi.ion_density",
        "spi.ion_velocity",
        "spi.ion_temperature",
        "spi.ion_energy_flux",
    }
    paths = {
        name: endpoint.plan(time).files[0].provider_path
        for name, endpoint in psp.endpoints().items()
    }
    assert paths["fields.magnetic_field"] == (
        "fields/l2/mag_rtn_1min/2021/psp_fld_l2_mag_rtn_1min_20210429_v*.cdf"
    )
    assert paths["spc.proton_velocity"] == "sweap/spc/l3/l3i/2021/psp_swp_spc_l3i_20210429_v*.cdf"
    assert paths["spi.ion_energy_flux"] == (
        "sweap/spi/l3/spi_sf00_l3_mom/2021/psp_swp_spi_sf00_l3_mom_20210429_v*.cdf"
    )
    plan = psp.spi.ion_density.plan(time)
    assert plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/psp/sweap/spi/l3/spi_sf00_l3_mom/2021/",
    )


def test_psp_fields_reads_tt2000_rtn_field(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_mag_day(store)
    view = spn.Project(tmp_path, store=store).view(time=spn.day("2021-04-29"), download="never")

    field = view.psp.fields.magnetic_field.load(missing="error")
    array = field.to_xarray()
    assert array.shape == (3, 3)
    assert array.attrs["frame"] == "RTN"
    assert "time_reference" not in array.attrs
    assert array.time.values[1] == np.datetime64("2021-04-29T00:01:00")
    np.testing.assert_array_equal(array.values[0], [-80.0, 20.0, 5.0])
    assert np.isnan(array.values[1]).all()
    assert field.availability is not None and field.availability.complete


def test_psp_spc_fits_keep_general_flag_and_positions_from_the_sun(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_spc_day(store)
    psp = spn.Psp(store=store, download="never")
    time = spn.day("2021-04-29")

    density = psp.spc.proton_density.load(time).to_xarray()
    velocity = psp.spc.proton_velocity.load(time)
    speed = psp.spc.proton_thermal_speed.load(time).to_xarray()

    np.testing.assert_array_equal(density.values[:1], [350.0])
    assert np.isnan(density.values[1])
    np.testing.assert_array_equal(density.data_quality.values, [0, 1])
    np.testing.assert_array_equal(velocity.to_xarray().sel(component="x").values, [320.0, 310.0])
    assert velocity.schema.frame == "RTN" and velocity.schema.quality == "data_quality"
    np.testing.assert_array_equal(speed.values, [60.0, 55.0])

    positions = psp.positions(time)
    assert (positions.frame, positions.origin, positions.name) == ("HCI", "SUN", "psp")
    np.testing.assert_allclose(positions.xyz_km[1], [1.2e7, 3.1e6, 1.0e5])
    assert "data_quality" not in psp.spc.position.load(time).to_xarray().coords


def test_psp_spi_moments_and_spectra_carry_per_record_energy_and_flags(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_spi_day(store)
    psp = spn.Psp(store=store, download="never")
    time = spn.day("2021-04-29")

    density = psp.spi.ion_density.load(time).to_xarray()
    assert density.attrs["time_reference"] == "interval_center"
    np.testing.assert_array_equal(density.data_quality.values, [0, 4])
    assert psp.spi.ion_velocity.load(time).to_xarray().shape == (2, 3)
    np.testing.assert_array_equal(psp.spi.ion_temperature.load(time).to_xarray().values, [40, 42])

    spectra = psp.spi.ion_energy_flux.load(time)
    array = spectra.to_xarray()
    assert array.dims == ("time", "energy_bin")
    assert array.energy.dims == ("time", "energy_bin")
    np.testing.assert_array_equal(array.energy.values[1], [5100.0, 1010.0, 205.0])
    assert np.isnan(array.values[1, 2])
    assert spectra.schema.log_scale and spectra.schema.default_yscale("energy") == "log"


def test_psp_picks_the_newest_version(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    old = _raw(
        store, "fields", "l2", "mag_rtn_1min", "2021", "psp_fld_l2_mag_rtn_1min_20210429_v01.cdf"
    )
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"old")
    newest = _write_mag_day(store, "psp_fld_l2_mag_rtn_1min_20210429_v03.cdf")

    loaded = spn.Psp(store=store, download="never").fields.magnetic_field.load(
        spn.day("2021-04-29")
    )

    assert loaded.files == (newest,)


def test_psp_plan_and_missing_reasons_without_network(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    psp = spn.Psp(store=spn.Store(tmp_path), download="never")
    time = spn.period("2018-10-05", "2018-10-07")

    plan = psp.fields.magnetic_field.plan(time)
    field = psp.fields.magnetic_field.load(time)

    assert plan.dataset_id == "psp.fields.magnetic_field"
    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert [unit.reason for unit in field.missing] == ["outside_coverage", "not_downloaded"]
    assert field.to_xarray().shape == (0, 3)
    assert psp.spi.ion_energy_flux.load(time).to_xarray().shape == (0, 0)
    with pytest.warns(UserWarning, match="PSP_FLD_L2_MAG_RTN_1MIN"):
        psp.fields.magnetic_field.load(time, missing="warn")
    with pytest.raises(spn.DatasetNotFoundError, match="psp_fld_l2_mag_rtn_1min_20181006"):
        psp.fields.magnetic_field.load(time, missing="error")
    with pytest.raises(ValueError, match="psp.spc.proton_density requires a time range"):
        psp.spc.proton_density.load()


def test_psp_file_without_records_in_the_window_is_reported(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_spc_day(store)
    result = spn.Psp(store=store, download="never").spc.proton_density.load(
        spn.period("2021-04-29T05:00", "2021-04-29T06:00")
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


def test_psp_downloads_the_newest_listed_file_into_year_folders(tmp_path, monkeypatch) -> None:
    source = spn.Store(tmp_path / "source")
    cdf_bytes = _write_mag_day(source).read_bytes()
    listing = (
        b'<a href="psp_fld_l2_mag_rtn_1min_20210429_v01.cdf">v1</a>'
        b'<a href="psp_fld_l2_mag_rtn_1min_20210429_v02.cdf">v2</a>'
        b'<a href="psp_fld_l2_mag_rtn_1min_20210430_v05.cdf">next day</a>'
    )
    urls: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> _Response:
        urls.append(url)
        return _Response(listing if url.endswith("/") else cdf_bytes)

    monkeypatch.setattr(archive, "urlopen", fake_urlopen)
    store = spn.Store(tmp_path / "store")
    loaded = spn.Psp(store=store).fields.magnetic_field.load(spn.day("2021-04-29"))

    base = "https://spdf.gsfc.nasa.gov/pub/data/psp/fields/l2/mag_rtn_1min/2021/"
    assert urls == [base, base + "psp_fld_l2_mag_rtn_1min_20210429_v02.cdf"]
    registered = store.raw_files(mission="psp", provider="nasa-spdf")
    assert registered["provider_path"].to_list() == [
        "fields/l2/mag_rtn_1min/2021/psp_fld_l2_mag_rtn_1min_20210429_v02.cdf"
    ]
    assert loaded.to_xarray().shape == (3, 3)


def test_reading_psp_without_cdflib_names_the_psp_extra(tmp_path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "cdflib", None)
    store = spn.Store(tmp_path / "store")
    path = _raw(store, "sweap", "spc", "l3", "l3i", "2021", "psp_swp_spc_l3i_20210429_v02.cdf")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a cdf")
    with pytest.raises(spn.BackendError, match=r"sopran\[psp\]"):
        spn.Psp(store=store, download="never").spc.proton_density.load(spn.day("2021-04-29"))


def test_psp_guides_and_top_level_load(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_spi_day(store)
    psp = spn.Psp()

    assert psp.guide().url == "https://nkzono99.github.io/sopran/data/psp/"
    assert psp.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/psp/"
    assert "| proton_velocity | time, component | km/s |" in psp.spc.guide().to_markdown()
    assert 'data.spectrogram(y="energy")' in psp.spi.ion_energy_flux.example().to_markdown()
    loaded = spn.load(
        "psp.spi.ion_energy_flux", spn.day("2021-04-29"), store=store, download="never"
    )
    assert loaded.to_xarray().shape == (2, 3)


@pytest.mark.network
def test_real_spdf_psp_files_load_and_replay_offline(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    time = spn.period("2021-04-29T00:00", "2021-04-29T00:30")
    psp = spn.Psp(store=store, download="missing")
    for endpoint in (
        psp.fields.magnetic_field,
        psp.spc.proton_density,
        psp.spi.ion_energy_flux,
    ):
        acquired = endpoint.load(time, missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(endpoint.load(time, download="never").xr)
