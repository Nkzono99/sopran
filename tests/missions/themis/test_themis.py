from __future__ import annotations

from email.message import Message
from io import BytesIO

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive


def _write_cdf(path, variables) -> None:
    from cdflib.cdfwrite import CDF as CdfWriter

    path.parent.mkdir(parents=True, exist_ok=True)
    writer = CdfWriter(str(path), cdf_spec={"Compressed": False})
    for name, (data_type, values, attrs) in variables.items():
        array = np.asarray(values)
        writer.write_var(
            {
                "Variable": name,
                "Data_Type": data_type,
                "Num_Elements": 1,
                "Rec_Vary": True,
                "Dim_Sizes": list(array.shape[1:]),
            },
            var_attrs=attrs,
            var_data=array,
        )
    writer.close()


def _unix(text: str) -> float:
    return float(np.datetime64(text, "ns").astype("int64")) / 1e9


def _write_themis_day(
    store: spn.Store, probe_id: str = "tha", day: str = "2008-02-26", *, version: int = 1
) -> None:
    from cdflib.cdfwrite import CDF as CdfWriter

    stamp = day.replace("-", "")
    times = np.array([_unix(f"{day}T00:00:00"), _unix(f"{day}T00:00:03"), _unix(f"{day}T12:00")])
    fill = np.float32(-1e30)
    raw = ("themis", "nasa-spdf", "themis", probe_id)
    _write_cdf(
        store.raw_path(*raw, "l2", "fgm", day[:4])
        / f"{probe_id}_l2_fgm_{stamp}_v{version:02d}.cdf",
        {
            f"{probe_id}_fgs_time": (CdfWriter.CDF_DOUBLE, times, {"UNITS": "sec"}),
            f"{probe_id}_fgs_gse": (
                CdfWriter.CDF_FLOAT,
                np.array([[1, 2, 3], [fill] * 3, [4, 5, 6]], dtype=np.float32),
                {"FILLVAL": fill, "UNITS": "nT GSE (All Qs)"},
            ),
            f"{probe_id}_fgs_gsm": (
                CdfWriter.CDF_FLOAT,
                np.array([[1, -2, 3.5], [7, 8, 9], [fill] * 3], dtype=np.float32),
                {"FILLVAL": fill, "UNITS": "nT GSM (All Qs)"},
            ),
        },
    )
    energy = np.array([[3000.0, 300.0], [3100.0, 310.0], [3200.0, np.nan]], dtype=np.float32)
    flux = np.array([[10.0, 30.0], [11.0, 31.0], [12.0, np.nan]])
    esa = {}
    for species in ("i", "e"):
        prefix = f"{probe_id}_pe{species}r"
        scale = 1.0 if species == "i" else 100.0
        esa[f"{prefix}_time"] = (CdfWriter.CDF_DOUBLE, times, {})
        esa[f"{prefix}_data_quality"] = (
            CdfWriter.CDF_INT4,
            [0, 128, -2147483648],
            {"FILLVAL": -2147483648},
        )
        esa[f"{prefix}_en_eflux"] = (CdfWriter.CDF_DOUBLE, flux * scale, {"FILLVAL": np.nan})
        esa[f"{prefix}_en_eflux_yaxis"] = (CdfWriter.CDF_FLOAT, energy, {})
        esa[f"{prefix}_density"] = (CdfWriter.CDF_DOUBLE, np.array([0.3, 0.4, 25.0]) * scale, {})
        esa[f"{prefix}_velocity_gse"] = (
            CdfWriter.CDF_DOUBLE,
            np.array([[150.0, -20.0, 5.0], [160.0, -21.0, 6.0], [np.nan] * 3]),
            {},
        )
        esa[f"{prefix}_delta_time"] = (CdfWriter.CDF_DOUBLE, [3.0, 3.1, 2.9], {})
    esa[f"{probe_id}_peif_time"] = (CdfWriter.CDF_DOUBLE, times[:1], {})
    esa[f"{probe_id}_peif_en_eflux"] = (CdfWriter.CDF_DOUBLE, flux[:1] * 2, {})
    esa[f"{probe_id}_peif_en_eflux_yaxis"] = (CdfWriter.CDF_FLOAT, energy[:1], {})
    _write_cdf(
        store.raw_path(*raw, "l2", "esa", day[:4])
        / f"{probe_id}_l2_esa_{stamp}_v{version:02d}.cdf",
        esa,
    )
    state_times = [_unix(f"{day}T00:00:00"), _unix(f"{day}T00:01:00")]
    _write_cdf(
        store.raw_path(*raw, "l1", "state", day[:4]) / f"{probe_id}_l1_state_{stamp}_v03.cdf",
        {
            f"{probe_id}_state_time": (CdfWriter.CDF_DOUBLE, state_times, {}),
            f"{probe_id}_pos_gse": (
                CdfWriter.CDF_REAL4,
                np.array([[60000, 1000, -2000], [60010, 1010, -1990]], dtype=np.float32),
                {},
            ),
            f"{probe_id}_pos_gsm": (
                CdfWriter.CDF_REAL4,
                np.array([[60000, 900, -2100], [60010, 905, -2095]], dtype=np.float32),
                {},
            ),
            f"{probe_id}_pos_sse": (
                CdfWriter.CDF_REAL4,
                np.array([[-1, -1, -1], [-1, -1, -1]], dtype=np.float32),
                {},
            ),
        },
    )


def test_themis_exposes_probes_a_d_e_with_spdf_paths() -> None:
    th = spn.Themis()
    time = spn.day("2008-02-26")

    assert "THEMIS-A (tha)" in str(th.info())
    assert "spn.artemis" in str(th.info())
    assert "Earth-centred" in str(th.d.info())
    for probe, probe_id in (("a", "tha"), ("d", "thd"), ("e", "the")):
        plan = getattr(th, probe).fgm.magnetic_field.plan(time)
        assert plan.dataset_id == f"themis.{probe}.fgm.magnetic_field"
        (planned,) = plan.files
        assert planned.provider_path == (
            f"themis/{probe_id}/l2/fgm/2008/{probe_id}_l2_fgm_20080226_v*.cdf"
        )
        assert planned.raw_path == f"raw/themis/nasa-spdf/{planned.provider_path}"
    state_plan = th.e.state.position.plan(time)
    assert state_plan.remote_directories == (
        "https://spdf.gsfc.nasa.gov/pub/data/themis/the/l1/state/2008/",
    )
    assert th.a.esa.ion_energy_flux.plan(time, mode="full").parameters == {
        "probe": "a",
        "spacecraft": "tha",
        "instrument": "esa",
        "mode": "full",
    }


def test_themis_endpoints_cover_every_probe_and_variable() -> None:
    endpoints = spn.Themis().endpoints()

    assert len(endpoints) == 3 * (2 + 7 + 2)
    assert {
        "a.fgm.magnetic_field",
        "d.fgm.magnetic_field_gsm",
        "e.esa.ion_energy_flux",
        "e.esa.electron_data_quality",
        "a.state.position",
        "d.state.position_gsm",
    } <= set(endpoints)
    th = spn.Themis()
    assert th.a.fgm.b is th.a.fgm.magnetic_field
    assert th.a.state.pos_gsm is th.a.state.position_gsm
    assert th.a.schema().instrument == "a"
    assert "aliases: b_gsm" in str(th.a.fgm.magnetic_field_gsm.info())
    assert "coverage: from 2007-02-17 (launch)" in str(th.a.fgm.magnetic_field.info())


def test_themis_reads_fgm_in_gse_and_gsm(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_themis_day(store)
    fgm = spn.Themis(store=store, download="never").a.fgm
    time = spn.day("2008-02-26")

    gse = fgm.magnetic_field.load(time).to_xarray()
    gsm = fgm.magnetic_field_gsm.load(time).to_xarray()

    assert gse.dims == ("time", "component")
    assert (gse.attrs["frame"], gsm.attrs["frame"]) == ("GSE", "GSM")
    assert gse.attrs["spacecraft"] == "tha" and gse.attrs["units"] == "nT"
    np.testing.assert_array_equal(gse.values, [[1, 2, 3], [np.nan] * 3, [4, 5, 6]])
    np.testing.assert_array_equal(gsm.values, [[1, -2, 3.5], [7, 8, 9], [np.nan] * 3])
    assert gse.time.values[1] == np.datetime64("2008-02-26T00:00:03", "ns")


def test_themis_reads_esa_flux_moments_and_quality(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_themis_day(store, "thd")
    esa = spn.Themis(store=store, download="never").d.esa
    time = spn.day("2008-02-26")

    flux = esa.ion_energy_flux.load(time).to_xarray()
    density = esa.ion_density.load(time).to_xarray()
    velocity = esa.ion_velocity.load(time).to_xarray()
    electrons = esa.electron_density.load(time).to_xarray()
    full = esa.ion_energy_flux.load(time, mode="full").to_xarray()

    assert flux.dims == ("time", "energy_bin")
    np.testing.assert_allclose(flux.coords["energy"].values[0], [3000.0, 300.0])
    np.testing.assert_allclose(flux.integration_time.values, [3.0, 3.1, 2.9])
    np.testing.assert_allclose(density.values, [0.3, 0.4, 25.0])
    np.testing.assert_array_equal(density.data_quality.values, [0, 128, np.nan])
    assert velocity.attrs["frame"] == "GSE" and velocity.attrs["units"] == "km/s"
    np.testing.assert_allclose(electrons.values, [30.0, 40.0, 2500.0])
    np.testing.assert_array_equal(
        esa.electron_data_quality.load(time).to_xarray().values, [0, 128, np.nan]
    )
    assert full.shape == (1, 2) and full.attrs["esa_mode"] == "full"
    assert np.isnan(full.integration_time.values).all()
    assert esa.ion_density.schema().time_reference == "interval_center"


def test_themis_state_and_positions_are_geocentric(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_themis_day(store, "the")
    view = spn.Project(tmp_path, store=store).view(time=spn.day("2008-02-26"), download="never")
    probe = view.themis.e

    gse = probe.state.position.load().to_xarray()
    gsm = probe.state.position_gsm.load().to_xarray()
    positions = probe.positions()

    assert (gse.attrs["frame"], gse.attrs["units"], gse.attrs["time_reference"]) == (
        "GSE",
        "km",
        "instant",
    )
    assert gsm.attrs["frame"] == "GSM"
    np.testing.assert_allclose(gsm.values, [[60000, 900, -2100], [60010, 905, -2095]])
    assert (positions.frame, positions.origin, positions.definition) == (
        "GSE",
        "EARTH",
        "spacecraft",
    )
    assert positions.name == "themis.e"
    np.testing.assert_allclose(
        positions.at(np.array(["2008-02-26T00:00:30"], dtype="datetime64[ns]")),
        [[60005, 1005, -1995]],
    )


def test_themis_availability_before_launch_and_missing_days(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    _write_themis_day(store)
    endpoint = spn.Themis(store=store, download="never").a.fgm.magnetic_field

    early = endpoint.load(spn.period("2007-02-16", "2007-02-18"))
    late = endpoint.load(spn.period("2008-02-26T13:00", "2008-02-27T01:00"))

    assert [unit.reason for unit in early.missing] == ["outside_coverage", "not_downloaded"]
    assert "launched on 2007-02-17" in early.missing[0].detail
    assert [unit.reason for unit in late.missing] == ["no_records", "not_downloaded"]
    assert endpoint.load(spn.day("2008-02-26")).availability.complete
    with pytest.raises(spn.DatasetNotFoundError, match="THEMIS A FGM"):
        endpoint.load(spn.day("2008-03-01"), missing="error")
    plan = endpoint.plan(spn.period("2007-02-16", "2007-02-18"))
    assert [item.status for item in plan.files] == ["unavailable", "remote"]


class _Response(BytesIO):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.headers = Message()
        self.headers["Content-Length"] = str(len(payload))

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def test_themis_downloads_the_newest_version_into_its_own_raw_tree(tmp_path, monkeypatch) -> None:
    source = spn.Store(tmp_path / "source")
    _write_themis_day(source, version=2)
    cdf_bytes = next(
        source.raw_path("themis", "nasa-spdf", "themis", "tha", "l2", "fgm", "2008").iterdir()
    ).read_bytes()
    listing = (
        b'<a href="tha_l2_fgm_20080226_v01.cdf">v1</a><a href="tha_l2_fgm_20080226_v02.cdf">v2</a>'
    )
    urls: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> _Response:
        urls.append(url)
        return _Response(listing if url.endswith("/") else cdf_bytes)

    monkeypatch.setattr(archive, "urlopen", fake_urlopen)
    store = spn.Store(tmp_path / "store")
    loaded = spn.Themis(store=store).a.fgm.magnetic_field.load(spn.day("2008-02-26"))

    base = "https://spdf.gsfc.nasa.gov/pub/data/themis/tha/l2/fgm/2008/"
    assert urls == [base, base + "tha_l2_fgm_20080226_v02.cdf"]
    registered = store.raw_files(mission="themis", provider="nasa-spdf")
    assert registered["provider_path"].to_list() == [
        "themis/tha/l2/fgm/2008/tha_l2_fgm_20080226_v02.cdf"
    ]
    assert loaded.to_xarray().shape == (3, 3)


def test_themis_day_absent_from_the_archive_is_not_in_archive(tmp_path, monkeypatch) -> None:
    def fake_urlopen(url: str, timeout: float) -> _Response:
        return _Response(b'<a href="tha_l2_fgm_20080227_v01.cdf">next day</a>')

    monkeypatch.setattr(archive, "urlopen", fake_urlopen)
    result = spn.Themis(store=spn.Store(tmp_path / "store")).a.fgm.magnetic_field.load(
        spn.day("2008-02-26")
    )

    assert [unit.reason for unit in result.missing] == ["not_in_archive"]


def test_reading_themis_without_cdflib_names_the_themis_extra(tmp_path, monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "cdflib", None)
    store = spn.Store(tmp_path / "store")
    path = store.raw_path(
        "themis", "nasa-spdf", "themis", "tha", "l2", "fgm", "2008", "tha_l2_fgm_20080226_v01.cdf"
    )
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a cdf")
    with pytest.raises(spn.BackendError, match=r"sopran\[themis\]"):
        spn.Themis(store=store, download="never").a.fgm.magnetic_field.load(spn.day("2008-02-26"))


def test_themis_errors_and_guides_point_to_the_themis_api() -> None:
    th = spn.Themis()

    with pytest.raises(AttributeError) as unknown:
        _ = th.a.fgm.field
    message = str(unknown.value)
    assert "THEMIS.A.FGM has no variable 'field'" in message
    assert "th.a.fgm.magnetic_field.load(time)" in message
    with pytest.raises(ValueError, match="Time range is required for THEMIS.D.ESA.ion_density"):
        th.d.esa.ion_density.load()

    guide = th.guide()
    assert "# THEMIS" in guide.to_markdown() and "spn.artemis" in guide.to_markdown()
    assert guide.url == "https://nkzono99.github.io/sopran/data/themis/"
    assert th.guide(language="en").url == "https://nkzono99.github.io/sopran/en/data/themis/"
    assert "| magnetic_field_gsm | time, component | nT |" in th.a.fgm.guide().to_markdown()
    assert "th.a.esa.ion_energy_flux.spectrogram(time)" in str(th.example().to_markdown())


def test_top_level_load_and_project_case_use_themis(tmp_path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = spn.Store(tmp_path / "store")
    _write_themis_day(store)
    root = tmp_path / "project"
    root.mkdir()
    (root / "sopran.toml").write_text(
        '[defaults]\ndownload = "never"\n\n'
        '[cases.substorm]\nstart = "2008-02-26T00:00:00"\nstop = "2008-02-27T00:00:00"\n',
        encoding="utf-8",
    )
    case = spn.Project(root, store=store).case("substorm")

    loaded = spn.load(
        "themis.a.esa.ion_energy_flux", spn.day("2008-02-26"), store=store, download="never"
    )
    stack = case.stack(
        case.themis.a.esa.ion_energy_flux.spectrogram(),
        case.themis.a.fgm.magnetic_field_gsm.lines(components="xz"),
    )

    assert loaded.to_xarray().shape == (3, 2)
    assert case.themis.download == "never"
    assert stack.plan().items == ("ion_energy_flux", "magnetic_field_gsm")
    assert len(stack.plot().axes) == 2


@pytest.mark.network
def test_real_spdf_themis_a_files_load_and_replay_offline(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    time = spn.period("2008-02-26T04:00", "2008-02-26T04:10")
    probe = spn.Themis(store=store, download="missing").a
    for endpoint in (
        probe.fgm.magnetic_field,
        probe.esa.ion_density,
        probe.state.position,
    ):
        acquired = endpoint.load(time, missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(endpoint.load(time, download="never").xr)
