from __future__ import annotations

import gzip
import json
import re
import types
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import sopran as spn
from sopran import Store
from sopran.core.errors import BackendError, ConfigError
from sopran.missions.kaguya import (
    PaceCalibration,
    PaceData,
    PaceRecord,
    pace_calibration_remote_files,
    pace_energy_counts,
    read_pace_fov,
    read_pace_info,
    read_pace_pbf,
)
from sopran.missions.kaguya import pace as pace_module
from sopran.missions.kaguya import pitch as pitch_module
from sopran.missions.kaguya.data import (
    KaguyaESA1Data,
    KaguyaPaceData,
    pitch_angle_spectrum_cache_target,
)


def test_read_pace_pbf_type01_summarizes_energy_counts(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    pace = read_pace_pbf(path)

    assert pace.sensor == 0
    assert pace.sensor_name == "ESA-S1"
    assert pace.headers[0]["type"] == 0x01
    assert 0x01 in pace.records

    counts = pace_energy_counts(pace)

    assert counts.shape == (1, 32)
    assert np.all(counts == 64)


def test_read_pace_pbf_accepts_python_backend(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    pace = read_pace_pbf(path, backend="python")

    assert pace.sensor == 0
    assert pace.headers[0]["type"] == 0x01
    assert pace_energy_counts(pace).shape == (1, 32)


def test_read_pace_pbf_rejects_unknown_backend(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    with pytest.raises(ValueError, match="backend"):
        read_pace_pbf(path, backend="missing")


def test_read_pace_pbf_uses_config_backend_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    def forbidden_native() -> object:
        raise AssertionError("backends.pace='python' must not import the native module")

    monkeypatch.setattr(pace_module, "_import_pace_native", forbidden_native)
    with spn.config.using(backends={"pace": "python"}):
        pace = read_pace_pbf(path)

    assert pace.backend == "python"
    assert pace.headers[0]["type"] == 0x01
    assert pace_energy_counts(pace).shape == (1, 32)


def test_read_pace_pbf_rejects_unknown_config_backend(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    with spn.config.using(backends={"pace": "fortran"}), pytest.raises(ConfigError, match="pace"):
        read_pace_pbf(path)


def test_kaguya_view_backends_select_pace_decoder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    target = store.raw_path("kaguya", "darts-pds3") / remote_file
    target.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(target, tmp_path / "scratch.dat")

    def forbidden_native() -> object:
        raise AssertionError("view backends.pace='python' must not import the native module")

    monkeypatch.setattr(pace_module, "_import_pace_native", forbidden_native)
    view = spn.Project(tmp_path).view(
        time=spn.day("2008-01-01"),
        download="never",
        backends={"pace": "python"},
    )
    kg = spn.Kaguya(store=store, download="never", view=view)

    data = kg.esa1.load(calibration=None)

    assert data.backend == "python"
    assert data.pace is not None
    assert data.pace.backend == "python"


def test_read_pace_pbf_auto_falls_back_to_python_and_records_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    def missing_native() -> object:
        raise ModuleNotFoundError("No module named 'sopran._native'", name="sopran._native")

    monkeypatch.setattr(pace_module, "_import_pace_native", missing_native)

    auto = read_pace_pbf(path, backend="auto")
    python = read_pace_pbf(path, backend="python")

    assert auto.backend == "python"
    assert auto.headers == python.headers
    assert pace_energy_counts(auto).tolist() == pace_energy_counts(python).tolist()
    with pytest.raises(BackendError, match="sopran._native is not installed"):
        read_pace_pbf(path, backend="rust")


def test_read_pace_pbf_rejects_native_module_without_decoder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)
    stale = types.ModuleType("sopran._native")
    monkeypatch.setattr(pace_module, "_import_pace_native", lambda: stale)

    for backend in ("auto", "rust"):
        with pytest.raises(BackendError, match="read_pace_pbf"):
            read_pace_pbf(path, backend=backend)  # type: ignore[arg-type]


def test_read_pace_pbf_rust_backend_uses_native_module(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)
    event = np.arange(16, dtype="<u4")
    counts = np.full((32, 4, 16), 2, dtype="<u2")
    trash = np.zeros((32, 4, 2), dtype="<u2")
    native = types.ModuleType("sopran._native")

    def read_native(files: list[str]) -> dict[str, object]:
        assert files == [str(path)]
        return {
            "sensor": 0,
            "headers": [
                {
                    "sensor": 0,
                    "type": 0x01,
                    "time_resolution": 16000,
                    "yyyymmdd": 20080101,
                    "hhmmss": 0,
                    "time": datetime(2008, 1, 1, 0, 0, 8, tzinfo=UTC).timestamp(),
                }
            ],
            "records": [
                {
                    "type": 0x01,
                    "index": 0,
                    "arrays": {
                        "event": {
                            "dtype": "<u4",
                            "shape": [16],
                            "data": event.tobytes(),
                        },
                        "cnt": {
                            "dtype": "<u2",
                            "shape": [32, 4, 16],
                            "data": counts.tobytes(),
                        },
                        "trash": {
                            "dtype": "<u2",
                            "shape": [32, 4, 2],
                            "data": trash.tobytes(),
                        },
                    },
                }
            ],
        }

    native.read_pace_pbf = read_native  # type: ignore[attr-defined]
    monkeypatch.setattr(pace_module, "_import_pace_native", lambda: native)

    pace = read_pace_pbf(path, backend="rust")

    assert pace.backend == "rust"
    assert pace.sensor == 0
    assert pace.headers[0]["type"] == 0x01
    assert pace_energy_counts(pace).tolist() == [[128] * 32]
    assert pace.record_order[0].arrays["cnt"].dtype == np.dtype("<u2")
    np.testing.assert_array_equal(pace.record_order[0].arrays["event"], event)


def test_read_pace_pbf_accepts_gzip_files(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    gz_path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat.gz"
    _write_type01_pbf(path)
    with path.open("rb") as source, gzip.open(gz_path, "wb") as target:
        target.write(source.read())

    pace = read_pace_pbf(gz_path)

    assert pace.source_files == (gz_path,)
    assert pace_energy_counts(pace).shape == (1, 32)


def test_read_pace_pbf_rust_backend_matches_python(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("sopran._native")
    path = tmp_path / "IPACE_PBF1_080101_ESA1_V003.dat"
    _write_type01_pbf(path)

    python = read_pace_pbf(path, backend="python")
    rust = read_pace_pbf(path, backend="rust")

    assert rust.sensor == python.sensor
    assert rust.headers == python.headers
    assert tuple(rust.records) == tuple(python.records)
    assert len(rust.record_order) == len(python.record_order)
    for rust_record, python_record in zip(rust.record_order, python.record_order, strict=True):
        assert rust_record.type == python_record.type
        assert rust_record.index == python_record.index
        assert rust_record.arrays.keys() == python_record.arrays.keys()
        for name in rust_record.arrays:
            np.testing.assert_array_equal(rust_record.arrays[name], python_record.arrays[name])


def test_pitch_angles_deg_uses_native_module_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = np.full((2, 2), 42.0)

    class Native:
        def pitch_angles_deg(
            self,
            theta_deg: np.ndarray,
            phi_deg: np.ndarray,
            magnetic_field: np.ndarray,
        ) -> np.ndarray:
            assert theta_deg.shape == (2, 2)
            assert phi_deg.shape == (2, 2)
            assert magnetic_field.tolist() == [1.0, 0.0, 0.0]
            return expected

    monkeypatch.setattr(pitch_module, "_native_module", lambda: Native(), raising=False)

    result = pitch_module.pitch_angles_deg(
        np.zeros((2, 2)),
        np.zeros((2, 2)),
        np.array([1.0, 0.0, 0.0]),
    )

    assert result is expected


def test_bin_energy_pitch_uses_native_module_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = np.full((32, 2), 7.0)

    class Native:
        def bin_energy_pitch(
            self,
            values: np.ndarray,
            pitch_deg: np.ndarray,
            detector_bins: np.ndarray,
            weights: np.ndarray,
            edges: np.ndarray,
            value: str,
            min_look_bins: int,
        ) -> np.ndarray:
            assert values.shape == (32, 4)
            assert pitch_deg.shape == (32, 4)
            assert detector_bins.shape == (32, 4)
            assert weights.shape == (32, 4)
            assert edges.tolist() == [0.0, 90.0, 180.0]
            assert value == "counts"
            assert min_look_bins == 1
            return expected

    monkeypatch.setattr(pitch_module, "_native_module", lambda: Native(), raising=False)

    result = pitch_module._bin_energy_pitch(
        values=np.ones((32, 4)),
        pitch_deg=np.zeros((32, 4)),
        detector_bins=np.ones((32, 4), dtype=int),
        weights=np.ones((32, 4)),
        edges=np.array([0.0, 90.0, 180.0]),
        value="counts",
        min_look_bins=1,
    )

    assert result is expected


def test_native_pitch_functions_match_python_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = pytest.importorskip("sopran._native")
    rng = np.random.default_rng(42)
    theta = rng.random((32, 64)) * 90.0 - 45.0
    phi = rng.random((32, 64)) * 360.0
    magnetic = np.array([1.0, 2.0, -0.5])
    values = rng.random((32, 64))
    values[0, 0] = np.nan
    pitch = rng.random((32, 64)) * 180.0
    detector = np.ones((32, 64), dtype=np.int64)
    detector[:, ::7] = 0
    weights = rng.random((32, 64))
    edges = np.linspace(0.0, 180.0, 17)
    monkeypatch.setattr(pitch_module, "_native_module", lambda: None)

    expected_pitch = pitch_module.pitch_angles_deg(theta, phi, magnetic)
    actual_pitch = native.pitch_angles_deg(theta, phi, magnetic)
    expected_counts = pitch_module._bin_energy_pitch(
        values=values,
        pitch_deg=pitch,
        detector_bins=detector,
        weights=weights,
        edges=edges,
        value="counts",
        min_look_bins=1,
    )
    actual_counts = native.bin_energy_pitch(
        values,
        pitch,
        detector,
        weights,
        edges,
        "counts",
        1,
    )
    expected_flux = pitch_module._bin_energy_pitch(
        values=values,
        pitch_deg=pitch,
        detector_bins=detector,
        weights=weights,
        edges=edges,
        value="energy_flux",
        min_look_bins=2,
    )
    actual_flux = native.bin_energy_pitch(
        values,
        pitch,
        detector,
        weights,
        edges,
        "energy_flux",
        2,
    )

    np.testing.assert_allclose(actual_pitch, expected_pitch)
    np.testing.assert_allclose(actual_counts, expected_counts)
    np.testing.assert_allclose(actual_flux, expected_flux)


def test_read_pace_pbf_type40_summarizes_ion_energy_counts(tmp_path: Path) -> None:
    path = tmp_path / "IPACE_PBF1_080101_IMA_V003.dat"
    _write_type40_pbf(path)

    pace = read_pace_pbf(path)
    counts = pace_energy_counts(pace)

    assert pace.sensor == 2
    assert pace.sensor_name == "IMA"
    assert pace.headers[0]["type"] == 0x40
    assert counts.shape == (1, 32)
    assert np.all(counts == 4096)


def test_read_pace_info_parses_esa1_gfactor_tables(tmp_path: Path) -> None:
    table = tmp_path / "ESA-S1_ENE_POL_AZ_GFACTOR_4X16_20090828.dat"
    table.write_text(
        "\n".join(
            [
                "RAM ENE POL AZ ENERGY POLAR AZIMUTH GFACTOR ENE_SQNO POL_SQNO",
                "0 1 2 3 0.25 -12.5 90.0 4.5 6 7",
            ]
        ),
        encoding="utf-8",
    )

    info = read_pace_info(table)

    assert info.keys() == {0}
    esa1 = info[0]
    assert esa1["ene_4x16"].shape == (8, 32, 4, 16)
    assert esa1["ene_4x16"][0, 1, 2, 3] == pytest.approx(0.25)
    assert esa1["pol_4x16"][0, 1, 2, 3] == pytest.approx(-12.5)
    assert esa1["az_4x16"][0, 1, 2, 3] == pytest.approx(90.0)
    assert esa1["gfactor_4x16"][0, 1, 2, 3] == pytest.approx(4.5)
    assert esa1["ene_sqno_4x16"][0, 1, 2, 3] == 6
    assert esa1["pol_sqno_4x16"][0, 1, 2, 3] == 7


def test_read_pace_fov_parses_esa1_angle_tables(tmp_path: Path) -> None:
    channel = tmp_path / "esas1-ch_angle"
    channel.write_text(
        "\n".join(
            [
                "AZ AZ64 AZ16",
                "3 22.5 67.5",
            ]
        ),
        encoding="utf-8",
    )
    polar = tmp_path / "esas1-pol_angle-RAM0"
    polar.write_text(
        "\n".join(
            [
                "ENE POL ENERGY_KEV POL16 POL4",
                "1 2 0.25 -12.5 -15.0",
            ]
        ),
        encoding="utf-8",
    )

    fov = read_pace_fov([channel, polar])

    assert fov.keys() == {0}
    esa1 = fov[0]
    assert esa1["az64"][3] == pytest.approx(22.5)
    assert esa1["az16"][3] == pytest.approx(67.5)
    assert esa1["ene"][0, 1] == pytest.approx(0.25)
    assert esa1["pol16"][0, 1, 2] == pytest.approx(-12.5)
    assert esa1["pol4"][0, 1, 2] == pytest.approx(-15.0)


def test_read_pace_fov_accepts_mixed_channel_angle_row_widths(tmp_path: Path) -> None:
    channel = tmp_path / "esas1-ch_angle"
    channel.write_text(
        "\n".join(
            [
                "AZ AZ64 AZ16",
                "0 1.0 2.0",
                "1 3.0",
            ]
        ),
        encoding="utf-8",
    )

    fov = read_pace_fov(channel)[0]

    assert fov["az64"][0] == pytest.approx(1.0)
    assert fov["az16"][0] == pytest.approx(2.0)
    assert fov["az64"][1] == pytest.approx(3.0)
    assert np.isnan(fov["az16"][1])


def test_pace_calibration_reports_sensor_table_coverage(tmp_path: Path) -> None:
    info_table = tmp_path / "ESA-S1_ENE_POL_AZ_GFACTOR_4X16_20090828.dat"
    info_table.write_text(
        "\n".join(
            [
                "RAM ENE POL AZ ENERGY POLAR AZIMUTH GFACTOR ENE_SQNO POL_SQNO",
                "0 1 2 3 0.25 -12.5 90.0 4.5 6 7",
            ]
        ),
        encoding="utf-8",
    )
    fov_table = tmp_path / "esas1-ch_angle"
    fov_table.write_text("AZ AZ64 AZ16\n3 22.5 67.5\n", encoding="utf-8")

    calibration = PaceCalibration(
        fov=read_pace_fov(fov_table),
        info=read_pace_info(info_table),
    )

    assert calibration.has_fov("ESA1")
    assert calibration.has_info("ESA1")
    assert calibration.coverage("ESA1") == {
        "fov": True,
        "info": True,
    }
    assert calibration.coverage("ESA2") == {
        "fov": False,
        "info": False,
    }


def test_pace_calibration_remote_files_lists_esa1_tables() -> None:
    files = pace_calibration_remote_files(["ESA1"])

    assert "public/FOV_ANGLE_070726/ESAS1/esas1-ch_angle" in files
    assert "public/FOV_ANGLE_070726/ESAS1/esas1-pol_angle-RAM7" in files
    assert (
        "public/Kaguya_MAP_PACE_information/ESA-S1_ENE_POL_AZ_GFACTOR_4X16_20090828.dat"
    ) in files


def test_kaguya_esa1_to_xarray_decodes_cached_pbf_counts(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store, download="never")

    ds = kg.esa1.load(spn.day("2008-01-01")).to_xarray()

    assert ds["counts"].shape == (1, 32, 64)
    assert int(ds["counts"].isel(time=0, energy=0).sum()) == 64
    assert ds["quality"].to_numpy().tolist() == [0]
    assert ds["quality"].attrs["units"] == "flag"
    assert str(ds["time"].values[0]) == "2008-01-01T00:00:08.000000000"


def test_kaguya_ima_to_xarray_decodes_cached_pbf_counts(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_IMA_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat", sensor=2)

    kg = spn.Kaguya(store=store, download="never")
    data = kg.ima.load(spn.day("2008-01-01"))
    ds = data.to_xarray()

    assert data.instrument == "IMA"
    assert ds.attrs["instrument"] == "IMA"
    assert ds.attrs["sensor"] == "IMA"
    assert ds["counts"].shape == (1, 32, 64)
    assert int(ds["counts"].isel(time=0, energy=0).sum()) == 64
    assert ds["energy"].attrs["description"].startswith("PACE IMA energy channel index")
    assert np.isnan(ds["energy_flux"].to_numpy()).all()


def test_kaguya_pace_data_accepts_energy_axis_after_sensor_axis() -> None:
    sample_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    record = PaceRecord(
        type=0x40,
        index=0,
        arrays={"cnt": np.ones((4, 32, 16), dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=2,
        headers=({"time": sample_time, "data_quality": 0},),
        records={0x40: (record,)},
        source_files=(),
        record_order=(record,),
    )
    data = KaguyaPaceData(time=spn.day("2008-08-02"), instrument="IMA")
    object.__setattr__(data, "pace", pace)

    dataset = data.to_xarray()
    frame = data.to_polars("counts", reduce_look="sum")

    assert dataset["counts"].shape == (1, 32, 64)
    assert dataset["counts"].values[0, 0, 0] == 1
    assert frame.shape == (32, 3)
    assert frame["counts"].to_list() == [64] * 32


def test_kaguya_esa1_to_energy_flux_uses_synthetic_gfactor() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[0, 0, 0] = 10
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    pace = PaceData(
        sensor=0,
        headers=(
            {
                "time": sample_time,
                "type": 0x01,
                "sensor": 0,
                "data_quality": 0,
                "sampl_time": 16,
                "svs_tbl": 0,
            },
        ),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    shape = (8, 32, 4, 16)
    info = {
        "gfactor_4x16": np.full(shape, 2.0, dtype=float),
        "ene_4x16": np.ones(shape, dtype=float),
    }
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(info={0: info}),
    )
    object.__setattr__(data, "pace", pace)

    flux = data.to_energy_flux()
    array = flux.to_xarray()

    assert flux.name == "energy_flux"
    assert array.shape == (1, 32, 64)
    assert array.values[0, 0, 0] == pytest.approx(10.0 / (1.0 * 2.0 * 0.6))
    assert array.values[0, 0, 1] == pytest.approx(0.0)
    assert array.attrs["physical_validity"] == "calibrated"
    assert array.attrs["calibration_status"] == "applied"
    assert array.attrs["efficiency"] == 0.6


def test_kaguya_esa1_uses_calibrated_energy_axis_for_spectra() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[:, 0, 0] = np.arange(1, 33, dtype=np.uint16)
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    pace = PaceData(
        sensor=0,
        headers=(
            {
                "time": sample_time,
                "type": 0x01,
                "sensor": 0,
                "data_quality": 0,
                "sampl_time": 16,
                "svs_tbl": 0,
            },
        ),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    shape = (8, 32, 4, 16)
    energy_kev = np.linspace(3.2, 0.1, 32)
    info = {
        "gfactor_4x16": np.ones(shape, dtype=float),
        "ene_4x16": np.broadcast_to(
            energy_kev[None, :, None, None],
            shape,
        ).copy(),
    }
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(info={0: info}),
    )
    object.__setattr__(data, "pace", pace)

    dataset = data.to_xarray()
    flux = data.to_energy_flux().to_xarray()

    np.testing.assert_allclose(dataset["energy"].to_numpy()[[0, -1]], [100.0, 3200.0])
    assert np.all(np.diff(dataset["energy"].to_numpy()) > 0)
    assert dataset["energy"].attrs["units"] == "eV"
    np.testing.assert_array_equal(dataset["energy_channel"].to_numpy(), np.arange(31, -1, -1))
    assert dataset["counts"].values[0, 0, 0] == 32
    assert dataset["energy_flux"].values[0, 0, 0] == pytest.approx(32.0 / 0.6)
    np.testing.assert_allclose(flux.coords["energy"].to_numpy(), dataset["energy"].to_numpy())


def test_kaguya_esa1_to_xarray_records_loaded_unapplied_calibration(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    info_shape = (8, 32, 4, 16)
    calibration = PaceCalibration(
        info={
            0: {
                "gfactor_4x16": np.ones(info_shape),
            }
        }
    )

    kg = spn.Kaguya(store=store)

    data = kg.esa1.load(spn.day("2008-01-01"), calibration=calibration)
    ds = data.to_xarray()

    assert data.info().lines[-1] == "calibration: fov=False, info=True, status=tables_loaded"
    assert ds.attrs["calibration"] == {
        "fov": False,
        "info": True,
        "status": "tables_loaded",
    }
    assert ds["energy_flux"].attrs["calibration"] == "applied"
    assert ds["energy_flux"].attrs["calibration_status"] == "applied"
    assert ds["energy_flux"].attrs["physical_validity"] == "calibrated"
    assert ds["energy"].attrs["description"].startswith("PACE ESA1 energy channel index")
    assert ds["energy"].attrs["units"] == "channel"
    assert ds["energy_flux"].to_numpy()[0, 0, 0] == pytest.approx(1.0 / 0.6)


def test_kaguya_esa1_to_xarray_filters_records_to_requested_time_range(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    ds = kg.esa1.load(spn.period("2008-01-01T00:00:09Z", "2008-01-01T00:00:10Z")).to_xarray()

    assert ds["counts"].shape == (0, 0, 0)


def test_kaguya_esa1_variable_endpoint_returns_loaded_data_array(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    counts = kg.esa1.counts.load(spn.day("2008-01-01"))
    axes = counts.plot()

    assert counts.to_xarray().shape == (1, 32, 64)
    assert counts.xr is counts.to_xarray()
    assert axes is not None


def test_kaguya_esa1_energy_flux_endpoint_loads_calibrated_flux(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    calibration = PaceCalibration(info={0: {"gfactor_4x16": np.full(shape, 2.0)}})
    kg = spn.Kaguya(store=store, download="never")
    monkeypatch.setattr(kg.esa1, "load_calibration", lambda *, download=None: calibration)

    flux = kg.esa1.energy_flux.load(
        spn.day("2008-01-01"),
        calibration="auto",
        download="never",
    )
    array = flux.to_xarray()

    assert flux.name == "energy_flux"
    assert array.shape == (1, 32, 64)
    assert array.values[0, 0, 0] == pytest.approx(1.0 / (1.0 * 2.0 * 0.6))
    assert array.attrs["physical_validity"] == "calibrated"
    assert array.attrs["calibration_status"] == "applied"


def test_kaguya_esa1_load_auto_calibrates_loaded_energy_flux(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    calibration = PaceCalibration(info={0: {"gfactor_4x16": np.full(shape, 2.0)}})
    kg = spn.Kaguya(store=store, download="never")
    monkeypatch.setattr(kg.esa1, "load_calibration", lambda *, download=None: calibration)

    data = kg.esa1.load(spn.day("2008-01-01"), download="never")
    flux = data.energy_flux
    array = flux.to_xarray()

    assert array.attrs["physical_validity"] == "calibrated"
    assert array.attrs["calibration_status"] == "applied"
    assert array.values[0, 0, 0] == pytest.approx(1.0 / (1.0 * 2.0 * 0.6))
    assert flux.plot() is not None


def test_kaguya_esa1_energy_flux_plot_defaults_to_log_energy_and_color(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.colors import LogNorm

    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    energy_kev = np.linspace(0.1, 3.2, 32)
    calibration = PaceCalibration(
        info={
            0: {
                "gfactor_4x16": np.full(shape, 2.0),
                "ene_4x16": np.broadcast_to(
                    energy_kev[None, :, None, None],
                    shape,
                ).copy(),
            }
        }
    )
    kg = spn.Kaguya(store=store, download="never")
    monkeypatch.setattr(kg.esa1, "load_calibration", lambda *, download=None: calibration)

    result = kg.esa1.energy_flux.plot(
        spn.day("2008-01-01"),
        calibration="auto",
        download="never",
    )

    assert result.axes[0].get_yscale() == "log"
    assert isinstance(result.axes[0].collections[0].norm, LogNorm)
    assert result.metadata["panels"][0]["yscale"] == "log"
    assert result.metadata["panels"][0]["log_color"] is True


def test_kaguya_esa1_energy_flux_endpoint_requires_calibration(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store, download="never")

    with pytest.raises(ValueError) as exc:
        kg.esa1.energy_flux.load(spn.day("2008-01-01"), download="never")

    message = str(exc.value)
    assert "KAGUYA ESA1 energy_flux requires PACE INFO calibration tables" in message
    assert "kg.esa1.counts.load(time)" in message
    assert "download='missing'" in message


def test_kaguya_esa1_variable_endpoint_can_plot_with_time(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    result = kg.esa1.counts.plot(
        spn.day("2008-01-01"),
        download="never",
        missing="warn",
    )

    assert result is not None
    assert result.metadata["dataset_id"] == "kaguya.esa1.counts"
    assert result.metadata["time_range"] == {
        "start": "2008-01-01T00:00:00Z",
        "stop": "2008-01-02T00:00:00Z",
    }
    assert result.metadata["metadata"]["endpoint"] == "kg.esa1.counts"
    assert result.metadata["metadata"]["instrument"] == "ESA1"
    assert result.metadata["metadata"]["variable"] == "counts"
    assert result.metadata["metadata"]["download"] == "never"
    assert result.metadata["metadata"]["missing"] == "warn"
    assert result.metadata["metadata"]["source_files"] == [str(cached)]
    assert result.metadata["metadata"]["provider_paths"] == [remote_file]
    assert result.metadata["metadata"]["schema"]["name"] == "counts"
    assert result.metadata["metadata"]["schema"]["dims"] == ["time", "energy", "look"]


def test_project_case_variable_endpoint_can_plot_with_case_time(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "sopran.toml").write_text(
        """
[cases.wake]
start = "2008-01-01T00:00:00"
stop = "2008-01-02T00:00:00"
""".strip(),
        encoding="utf-8",
    )
    case = spn.Project(project_root, store=store).case("wake")

    axes = case.kaguya.esa1.counts.plot()

    assert axes is not None


def test_loaded_sopran_array_builds_spectrogram_plot_item(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)
    counts = kg.esa1.counts.load(spn.day("2008-01-01"))
    quality = kg.esa1.quality.load(spn.day("2008-01-01"))

    stack = spn.stack(counts.spectrogram(y="energy"), quality.line())

    assert stack.plan().items == ("counts", "quality")
    assert len(stack.plot().axes) == 2


def test_kaguya_variable_endpoint_builds_lazy_plot_items(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)
    time = spn.day("2008-01-01")

    stack = spn.stack(
        kg.esa1.counts.spectrogram(time, y="energy"),
        kg.esa1.quality.line(time),
    )

    assert stack.plan().items == ("counts", "quality")
    assert len(stack.plot().axes) == 2


def test_project_case_variable_endpoint_builds_lazy_plot_items(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "sopran.toml").write_text(
        """
[cases.wake]
start = "2008-01-01T00:00:00"
stop = "2008-01-02T00:00:00"
""".strip(),
        encoding="utf-8",
    )

    case = spn.Project(project_root, store=store).case("wake")

    stack = case.stack(
        case.kaguya.esa1.counts.spectrogram(y="energy"),
        case.kaguya.esa1.quality.line(),
    )

    assert stack.plan().items == ("counts", "quality")
    assert len(stack.plot().axes) == 2


def test_top_level_load_dispatches_kaguya_variable_dataset_id(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    counts = spn.load("kaguya.esa1.counts", spn.day("2008-01-01"), store=store)

    assert counts.name == "counts"
    assert counts.to_xarray().shape == (1, 32, 64)


def test_kaguya_esa1_to_polars_sums_counts_by_energy(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    frame = kg.esa1.load(spn.day("2008-01-01")).to_polars("counts", reduce_look="sum")

    assert frame.columns == ["time", "energy", "counts"]
    assert frame.height == 32
    assert frame["counts"].to_list() == [64] * 32


def test_kaguya_esa1_to_pandas_wraps_polars_conversion(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    frame = kg.esa1.load(spn.day("2008-01-01")).to_pandas("counts", reduce_look="sum")

    assert list(frame.columns) == ["time", "energy", "counts"]
    assert len(frame) == 32
    assert frame["counts"].tolist() == [64] * 32


def test_kaguya_esa1_pitch_angle_spectrum_bins_counts_by_energy_and_pitch(tmp_path: Path) -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[0, 0, 0] = 5
    counts[0, 0, 8] = 7
    counts[1, 0, 0] = 11
    calibration_record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.full_like(counts, 99)},
    )
    record = PaceRecord(
        type=0x01,
        index=1,
        arrays={
            "cnt": counts,
            "trash": np.zeros((32, 4, 2), dtype=np.uint16),
        },
    )
    pace = PaceData(
        sensor=0,
        headers=(
            {
                "time": sample_time,
                "mode": 0x29,
                "type": 0x01,
                "sensor": 0,
                "svs_tbl": 0,
                "sampl_time": 16000,
                "time_resolution": 16000,
                "data_quality": 0,
            },
            {
                "time": sample_time + 2.0,
                "mode": 0x14,
                "type": 0x01,
                "sensor": 0,
                "svs_tbl": 0,
                "sampl_time": 16000,
                "time_resolution": 16000,
                "data_quality": 0,
            },
        ),
        records={0x01: (calibration_record, record)},
        source_files=(),
        record_order=(calibration_record, record),
    )
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    store = Store(tmp_path / "store")
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
        store=store,
    )
    object.__setattr__(data, "pace", pace)

    spectrum = data.pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        cache="use",
        variant_id="relative_exposure_pitch2",
    )
    array = spectrum.to_xarray()

    assert spectrum.name == "pitch_angle_spectrum"
    assert array.dims == ("time", "energy", "pitch_angle")
    assert array.shape == (1, 32, 2)
    assert array.coords["pitch_angle"].values.tolist() == [45.0, 135.0]
    assert array.values[0, 0, 0] == pytest.approx(5.0)
    assert array.values[0, 0, 1] == pytest.approx(7.0)
    assert array.values[0, 1, 0] == pytest.approx(11.0)
    assert array.coords["exposure"].dims == ("time", "energy", "pitch_angle")
    assert np.all(array.coords["exposure"].values > 0.0)
    assert array.coords["exposure"].attrs["mode"] == "relative"
    assert array.coords["pace_data_mode"].values.tolist() == [0x14]
    assert array.coords["pace_data_type"].values.tolist() == [0x01]
    assert array.attrs["pace_data_mode_policy"] == "esa_look_quality_v2"
    assert array.attrs["excluded_pace_data_modes"] == []
    assert spectrum.metadata["operations"] == [
        {
            "operation": "pitch_angle_spectrum",
            "parameters": {
                "value": "counts",
                "pitch_edges": [0.0, 90.0, 180.0],
                "look_frame": "SELENE_M_SPACECRAFT",
                "magnetic_frame": None,
                "min_look_bins": 1,
                "cadence_seconds": None,
                "count_correction": "none",
                "count_correction_order": "trash_then_event",
                "exposure_mode": "relative",
                "pace_data_mode_policy": "esa_look_quality_v2",
                "geometry_policy": "bounded_geometry_v2",
                "excluded_pace_data_modes": [],
                "backend": pitch_module.pitch_backend(),
                "pace_backend": None,
            },
        }
    ]

    cached = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
        store=store,
    ).pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        cache="use",
        variant_id="relative_exposure_pitch2",
    )
    cached_array = cached.to_xarray()

    assert cached_array.coords["energy_eV"].values.tolist() == (
        array.coords["energy_eV"].values.tolist()
    )
    assert cached_array.coords["exposure"].values.tolist() == (
        array.coords["exposure"].values.tolist()
    )
    assert cached_array.coords["exposure"].attrs["mode"] == "relative"
    assert cached_array.coords["detector_samples"].values.tolist() == (
        array.coords["detector_samples"].values.tolist()
    )
    assert cached_array.coords["integration_time_seconds"].values.tolist() == (
        array.coords["integration_time_seconds"].values.tolist()
    )
    assert cached_array.coords["pace_data_mode"].values.tolist() == [0x14]
    assert cached_array.coords["pace_data_type"].values.tolist() == [0x01]
    assert cached_array.attrs["count_correction"] == "none"
    assert cached_array.attrs["count_correction_order"] == "trash_then_event"
    assert cached_array.attrs["pace_data_mode_policy"] == "esa_look_quality_v2"
    assert cached_array.attrs["excluded_pace_data_modes"] == []
    for coordinate in (
        "pace_submode", "pace_svs_tbl", "pace_data_quality", "record_duration_seconds"
    ):
        np.testing.assert_array_equal(cached_array.coords[coordinate], array.coords[coordinate])
        assert (
            cached_array.coords[coordinate].attrs["units"]
            == array.coords[coordinate].attrs["units"]
        )

    reconfigured = data.pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        count_correction="trash",
        cache="use",
        variant_id="relative_exposure_pitch2",
    ).to_xarray()
    assert reconfigured.attrs["count_correction"] == "trash"
    assert (
        store.dataset(
            "kaguya.esa1.counts_pitch_angle_spectrum",
            layer="features",
            variant_id="relative_exposure_pitch2",
        ).manifest()["variant"]["count_correction"]
        == "trash"
    )

    stored = store.dataset(
        "kaguya.esa1.counts_pitch_angle_spectrum",
        layer="features",
        variant_id="relative_exposure_pitch2",
    )
    first_shard = stored.root / str(stored.shards()[0]["path"])
    obsolete_shard = stored.root / "shards" / "part-001.parquet"
    obsolete_shard.write_bytes(first_shard.read_bytes())
    obsolete_row = (
        stored.catalog().head(1).with_columns(pl.lit("shards/part-001.parquet").alias("path"))
    )
    pl.concat((stored.catalog(), obsolete_row)).write_parquet(stored.catalog_path)
    stale_manifest = stored.manifest()
    stale_manifest["variant"]["pace_data_mode_policy"] = "legacy"
    stored.manifest_path.write_text(
        json.dumps(stale_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    counts[0, 0, 0] = 13

    rebuilt = data.pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        cache="use",
        variant_id="relative_exposure_pitch2",
    ).to_xarray()

    assert rebuilt.values[0, 0, 0] == pytest.approx(13.0)
    assert stored.manifest()["variant"]["pace_data_mode_policy"] == ("esa_look_quality_v2")
    assert not obsolete_shard.exists()


def test_combined_pitch_angle_spectrum_aligns_esa1_esa2_energy_and_fov(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    xr = pytest.importorskip("xarray")
    instant = np.datetime64("2008-01-01T00:00:00", "ns")
    pitch = np.array([45.0, 135.0])

    def spectrum(
        energy: np.ndarray,
        rate: float,
        exposure_value: float,
        pitch_index: int,
        data_type: int,
    ) -> object:
        exposure = np.full((1, energy.size, pitch.size), np.nan)
        counts = np.full_like(exposure, np.nan)
        exposure[0, :, pitch_index] = exposure_value
        counts[0, :, pitch_index] = rate * exposure_value
        array = xr.DataArray(
            counts,
            dims=("time", "energy", "pitch_angle"),
            coords={
                "time": [instant],
                "energy": np.arange(energy.size),
                "pitch_angle": pitch,
                "energy_eV": (("time", "energy"), energy[None, :]),
                "exposure": (
                    ("time", "energy", "pitch_angle"),
                    exposure,
                ),
                "pace_data_mode": ("time", [0x14]),
                "pace_data_type": ("time", [data_type]),
            },
            attrs={"pitch_edges": [0.0, 90.0, 180.0]},
        )
        return types.SimpleNamespace(to_xarray=lambda: array)

    products = iter(
        (
            spectrum(np.array([10.0, 100.0, 1000.0]), 2.0, 5.0, 0, 0x01),
            spectrum(np.array([20.0, 200.0, 2000.0]), 4.0, 10.0, 1, 0x03),
        )
    )
    monkeypatch.setattr(
        pitch_module,
        "build_pitch_angle_spectrum",
        lambda **_kwargs: next(products),
    )
    paces = (
        PaceData(sensor=0, headers=(), records={}, source_files=(), record_order=()),
        PaceData(sensor=1, headers=(), records={}, source_files=(), record_order=()),
    )

    combined = pitch_module.build_combined_pitch_angle_spectrum(
        paces=paces,
        time=spn.day("2008-01-01"),
        calibration=None,
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        options=pitch_module.PitchAngleSpectrumOptions(pitch_bins=np.array([0.0, 90.0, 180.0])),
        energy_bins=2,
    ).to_xarray()

    rate = combined.values / combined.coords["exposure"].values
    assert combined.coords["energy_eV"].values[0] == pytest.approx(
        [np.sqrt(20.0 * np.sqrt(20_000.0)), np.sqrt(np.sqrt(20_000.0) * 1000.0)]
    )
    assert rate[0, :, 0] == pytest.approx([2.0, 2.0])
    assert rate[0, :, 1] == pytest.approx([4.0, 4.0])
    assert combined.attrs["source_sensors"] == ["ESA-S1", "ESA-S2"]
    assert combined.attrs["energy_alignment"] == ("log_energy_count_rebin_common_range")
    assert combined.coords["pace_data_mode_esa_s1"].values.tolist() == [0x14]
    assert combined.coords["pace_data_mode_esa_s2"].values.tolist() == [0x14]
    assert combined.coords["pace_data_type_esa_s1"].values.tolist() == [0x01]
    assert combined.coords["pace_data_type_esa_s2"].values.tolist() == [0x03]


def test_aligned_pitch_spectra_filter_internal_counts_before_cadence_sampling() -> None:
    start = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()

    def pace(sensor: int, offset: float, calibration_mode: int) -> PaceData:
        records = tuple(PaceRecord(type=0x01, index=index, arrays={}) for index in range(2))
        headers = (
            {
                "time": start + 10.0 + offset,
                "mode": 0x14,
                "type": 0x01,
                "sensor": sensor,
            },
            {
                "time": start + 60.0 + offset,
                "mode": calibration_mode,
                "type": 0x01,
                "sensor": sensor,
            },
        )
        return PaceData(
            sensor=sensor,
            headers=headers,
            records={0x01: records},
            source_files=(),
            record_order=records,
        )

    aligned = pitch_module._aligned_sampled_paces(
        (pace(0, 0.0, 0x91), pace(1, 1.0, 0x92)),
        spn.day("2008-01-01"),
        cadence_seconds=120.0,
        max_time_offset_seconds=2.0,
    )

    assert [item.index for item in aligned[0].record_order] == [0]
    assert [item.index for item in aligned[1].record_order] == [0]
    for item in aligned:
        assert [item.headers[record.index]["mode"] for record in item.record_order] == [0x14]


def test_aligned_pitch_angle_spectra_preserve_sensor_surfaces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    time = spn.day("2008-01-01")
    options = pitch_module.PitchAngleSpectrumOptions(
        pitch_bins=np.array([0.0, 90.0, 180.0]),
    )

    def spectrum(sensor_offset: float, second_offset: int) -> object:
        times = np.asarray(
            [
                np.datetime64("2008-01-01T00:00:00", "ns"),
                np.datetime64("2008-01-01T00:00:10", "ns"),
            ]
        ) + np.timedelta64(second_offset, "s")
        values = np.full((2, 3, 2), sensor_offset, dtype=float)
        energies = np.broadcast_to(
            np.asarray([10.0, 100.0, 1000.0]) + sensor_offset,
            (2, 3),
        ).copy()
        return pitch_module._pitch_spectrum_array(
            values=values,
            time_values=times,
            energy_values=energies,
            exposure_values=np.ones_like(values),
            exposure_mode="relative",
            pitch_centers=np.asarray([45.0, 135.0]),
            pitch_edges=np.asarray([0.0, 90.0, 180.0]),
            time=time,
            files=(),
            options=options,
        )

    products = iter((spectrum(1.0, 0), spectrum(2.0, 1)))
    monkeypatch.setattr(
        pitch_module,
        "build_pitch_angle_spectrum",
        lambda **_kwargs: next(products),
    )
    records = tuple(PaceRecord(type=0x01, index=i, arrays={}) for i in range(2))
    paces = tuple(
        PaceData(
            sensor=sensor,
            headers=tuple(
                dict(time=time.start.timestamp() + 10 * i + sensor, mode=0x14) for i in range(2)
            ),
            records={0x01: records},
            source_files=(),
            record_order=records,
        )
        for sensor in (0, 1)
    )

    aligned = pitch_module.build_aligned_pitch_angle_spectra(
        paces=paces,
        time=time,
        calibration=None,
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        options=options,
        max_time_offset_seconds=2.0,
    )

    assert set(aligned) == {"ESA-S1", "ESA-S2"}
    esa1 = aligned["ESA-S1"].to_xarray()
    esa2 = aligned["ESA-S2"].to_xarray()
    assert esa1.sizes["time"] == esa2.sizes["time"] == 2
    assert np.all(esa1.values == 1.0)
    assert np.all(esa2.values == 2.0)
    assert np.all(esa1.coords["energy_eV"].values != esa2.coords["energy_eV"].values)
    assert aligned["ESA-S1"].metadata["operations"][-1]["operation"] == (
        "align_pitch_angle_spectra"
    )
    assert esa1.attrs["joint_input_status"] == "usable"
    assert esa1.attrs["record_selection"]["eligible_records"] == 2


@pytest.mark.parametrize("second_mode", [0x92, 0x14])
def test_aligned_empty_spectra_record_mode_exclusions(second_mode: int) -> None:
    period = spn.day("2008-01-01")
    records = tuple(PaceRecord(type=0x01, index=i, arrays={}) for i in range(3))
    paces = tuple(
        PaceData(
            sensor=sensor,
            records={0x01: records},
            source_files=(),
            record_order=records,
            headers=(
                dict(time=period.start.timestamp(), mode=mode),
                dict(time=period.stop.timestamp(), mode=0x14),
                dict(time=None),
            ),
        )
        for sensor, mode in enumerate((0x91, second_mode))
    )
    spectra = pitch_module.build_aligned_pitch_angle_spectra(
        paces=paces,
        time=period,
        calibration=None,
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        options=pitch_module.PitchAngleSpectrumOptions(pitch_bins=16),
    )
    for sensor, spectrum in spectra.items():
        array = spectrum.to_xarray()
        assert array.sizes["time"] == 0
        assert array.attrs["joint_input_status"] == "excluded_by_record_policy"
        selection = array.attrs["record_selection"]
        assert selection["records_in_range"] == 1
        assert selection["matched_records"] == 0
        assert selection["eligible_records"] == int(sensor == "ESA-S2" and second_mode == 0x14)


def test_pitch_angle_spectrum_skips_spice_attitude_gaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    records = tuple(
        PaceRecord(
            type=0x01,
            index=index,
            arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
        )
        for index in range(2)
    )
    headers = tuple(
        {
            "time": start + index,
            "type": 0x01,
            "sensor": 0,
            "svs_tbl": 0,
            "sampl_time": 16000,
            "time_resolution": 16000,
            "data_quality": 0,
        }
        for index in range(2)
    )
    pace = PaceData(
        sensor=0,
        headers=headers,
        records={0x01: records},
        source_files=(),
        record_order=records,
    )
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    monkeypatch.setattr(
        pitch_module,
        "_magnetic_vectors_at",
        lambda *_args, **_kwargs: np.asarray([[1.0, 0.0, 0.0], [np.nan, np.nan, np.nan]]),
    )

    spectrum = pitch_module.build_pitch_angle_spectrum(
        pace=pace,
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
        magnetic_field=np.asarray([1.0, 0.0, 0.0]),
        options=pitch_module.PitchAngleSpectrumOptions(pitch_bins=16),
    ).to_xarray()

    assert spectrum.sizes["time"] == 1
    assert spectrum.coords["time"].values[0] == np.datetime64("2008-01-01T00:00:00")
    assert spectrum.attrs["geometry_rejected_times_unix"] == [start + 1]


def test_kaguya_esa1_pitch_angle_spectrum_requires_angle_calibration() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "type": 0x01, "sensor": 0, "svs_tbl": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    data = KaguyaESA1Data(time=spn.day("2008-01-01"))
    object.__setattr__(data, "pace", pace)

    with pytest.raises(ValueError, match="requires PACE angle calibration"):
        data.pitch_angle_spectrum(magnetic_field=np.array([1.0, 0.0, 0.0]))


def test_kaguya_esa1_pitch_angle_spectrum_bins_energy_flux() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[0, 0, 0] = 6
    counts[0, 0, 8] = 12
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    pace = PaceData(
        sensor=0,
        headers=(
            {
                "time": sample_time,
                "type": 0x01,
                "sensor": 0,
                "svs_tbl": 0,
                "sampl_time": 16,
                "time_resolution": 16,
                "data_quality": 0,
            },
        ),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    shape = (8, 32, 4, 16)
    az16 = np.linspace(0.0, 360.0, 16, endpoint=False)
    fov = {
        "az16": az16,
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    info = {
        "gfactor_4x16": np.full(shape, 2.0, dtype=float),
        "ene_4x16": np.broadcast_to(
            np.arange(32, dtype=float)[None, :, None, None],
            shape,
        ).copy(),
        "pol_4x16": np.zeros(shape, dtype=float),
        "az_4x16": np.broadcast_to(az16[None, None, None, :], shape).copy(),
    }
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}, info={0: info}),
    )
    object.__setattr__(data, "pace", pace)

    spectrum = data.pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        value="energy_flux",
        pitch_bins=np.array([0.0, 90.0, 180.0]),
    )
    array = spectrum.to_xarray()

    assert array.attrs["value"] == "energy_flux"
    assert array.attrs["units"] == "eV/(cm^2 s sr eV)"
    assert array.coords["integration_time_seconds"].values[0] == pytest.approx(1.0)
    assert array.coords["detector_samples"].values[0, 0].tolist() == [28.0, 36.0]
    assert array.values[0, 0, 0] == pytest.approx(6.0 / (1.0 * 2.0 * 0.6) / 28.0)
    assert array.values[0, 0, 1] == pytest.approx(12.0 / (1.0 * 2.0 * 0.6) / 36.0)


def test_pace_count_correction_matches_spedas_trash_then_event_scaling() -> None:
    counts = np.zeros((32, 4, 2), dtype=np.uint16)
    counts[0, 0] = [2, 2]
    counts[1, 0] = [1, 3]
    trash = np.zeros((32, 4, 2), dtype=np.uint16)
    trash[0, 0] = [1, 3]
    event = np.zeros(16, dtype=np.uint32)
    event[0] = 24
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": counts, "event": event, "trash": trash},
    )

    trash_factor = pitch_module._pace_count_correction_factor(
        record,
        counts.astype(float),
        "trash",
    )
    combined_factor = pitch_module._pace_count_correction_factor(
        record,
        counts.astype(float),
        "event_trash",
    )

    assert trash_factor[0, 0].tolist() == pytest.approx([2.0, 2.0])
    assert trash_factor[1, 0].tolist() == pytest.approx([1.0, 1.0])
    # Trash correction yields 12 counts in energy pair 0/1; event telemetry
    # reports 24, so the subsequent event multiplier is another factor of 2.
    assert combined_factor[0, 0].tolist() == pytest.approx([4.0, 4.0])
    assert combined_factor[1, 0].tolist() == pytest.approx([2.0, 2.0])


def test_pace_count_correction_keeps_raw_counts_and_adjusts_exposure() -> None:
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[0, 0, 0] = 4
    trash = np.zeros((32, 4, 2), dtype=np.uint16)
    trash[0, 0] = [2, 2]
    event = np.zeros(16, dtype=np.uint32)
    event[0] = 8
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": counts, "event": event, "trash": trash},
    )
    header = {"svs_tbl": 0, "sampl_time": 16}
    shape = (8, 32, 4, 16)
    info = {
        "gfactor_4x16": np.full(shape, 2.0, dtype=float),
        "ene_4x16": np.broadcast_to(
            np.arange(32, dtype=float)[None, :, None, None],
            shape,
        ).copy(),
        "pol_4x16": np.zeros(shape, dtype=float),
        "az_4x16": np.zeros(shape, dtype=float),
    }
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    calibration = PaceCalibration(fov={0: fov}, info={0: info})

    angular = pitch_module._record_angular_data(
        record,
        header,
        0,
        calibration,
        value="counts",
        count_correction="event_trash",
    )

    # Trash doubles the one observed cell, while the event total agrees with
    # that corrected pair total. Raw count remains integer-valued and the same
    # corrected rate is represented by halving effective exposure.
    assert angular.values[0, 0] == 4.0
    assert angular.exposure[0, 0] == pytest.approx((1.0 * 2.0 * 0.6) / 2.0)
    assert angular.values[0, 0] / angular.exposure[0, 0] == pytest.approx(8.0 / (1.0 * 2.0 * 0.6))

    energy_flux = pitch_module._record_angular_data(
        record,
        header,
        0,
        calibration,
        value="energy_flux",
        count_correction="event_trash",
    )
    assert energy_flux.values[0, 0] == pytest.approx(8.0 / (1.0 * 2.0 * 0.6))


def test_pace_count_correction_requires_requested_telemetry() -> None:
    counts = np.ones((32, 4, 16), dtype=float)
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})

    with pytest.raises(ValueError, match="trash telemetry"):
        pitch_module._pace_count_correction_factor(record, counts, "trash")
    with pytest.raises(ValueError, match="event telemetry"):
        pitch_module._pace_count_correction_factor(record, counts, "event")


def test_pace_count_correction_still_skips_unsupported_record_shapes() -> None:
    sample_time = datetime(2008, 1, 1, tzinfo=UTC).timestamp()
    unsupported = PaceRecord(
        type=0x03,
        index=0,
        arrays={
            "cnt": np.ones((32, 8, 64), dtype=np.uint16),
            "event": np.ones(16, dtype=np.uint32),
            "trash": np.zeros((32, 8, 2), dtype=np.uint16),
        },
    )
    supported = PaceRecord(
        type=0x01,
        index=1,
        arrays={
            "cnt": np.ones((32, 4, 16), dtype=np.uint16),
            "event": np.full(16, 128, dtype=np.uint32),
            "trash": np.zeros((32, 4, 2), dtype=np.uint16),
        },
    )
    headers = (
        {"time": sample_time, "type": 0x03, "sensor": 0, "svs_tbl": 0},
        {
            "time": sample_time + 1.0,
            "type": 0x01,
            "sensor": 0,
            "svs_tbl": 0,
            "sampl_time": 16000,
        },
    )
    pace = PaceData(
        sensor=0,
        headers=headers,
        records={0x03: (unsupported,), 0x01: (supported,)},
        source_files=(),
        record_order=(unsupported, supported),
    )
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }

    spectrum = pitch_module.build_pitch_angle_spectrum(
        pace=pace,
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
        magnetic_field=np.asarray([1.0, 0.0, 0.0]),
        options=pitch_module.PitchAngleSpectrumOptions(
            pitch_bins=16,
            count_correction="event_trash",
        ),
    ).to_xarray()

    assert spectrum.sizes["time"] == 1
    assert spectrum.coords["pace_data_type"].values.tolist() == [0x01]


def test_kaguya_esa1_pitch_angle_spectrum_energy_flux_requires_info() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "type": 0x01, "sensor": 0, "svs_tbl": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
    )
    object.__setattr__(data, "pace", pace)

    with pytest.raises(ValueError, match="energy_flux requires PACE INFO calibration"):
        data.pitch_angle_spectrum(
            magnetic_field=np.array([1.0, 0.0, 0.0]),
            value="energy_flux",
        )


def test_kaguya_esa1_energy_flux_endpoint_pitch_spectrogram_writes_feature_store(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    az16 = np.linspace(0.0, 360.0, 16, endpoint=False)
    calibration = PaceCalibration(
        info={
            0: {
                "gfactor_4x16": np.full(shape, 2.0, dtype=float),
                "ene_4x16": np.broadcast_to(
                    np.arange(32, dtype=float)[None, :, None, None],
                    shape,
                ).copy(),
                "pol_4x16": np.zeros(shape, dtype=float),
                "az_4x16": np.broadcast_to(az16[None, None, None, :], shape).copy(),
            }
        }
    )
    kg = spn.Kaguya(store=store, download="never")

    item = kg.esa1.energy_flux.pitch_spectrogram(
        spn.day("2008-01-01"),
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        calibration=calibration,
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        cache="use",
        variant_id="constant_bx_pitch2",
        download="never",
    )

    assert item.y == "pitch_angle"
    assert item.name == "pitch_angle_spectrum_pitch"
    record = store.dataset(
        "kaguya.esa1.energy_flux_pitch_angle_spectrum",
        layer="features",
        variant_id="constant_bx_pitch2",
    )
    manifest = record.manifest()
    assert manifest["product"] == "energy_flux_pitch_angle_spectrum"
    assert manifest["parameters"]["operations"][0]["parameters"]["value"] == "energy_flux"
    frame = record.scan().collect()
    assert {
        "time",
        "energy",
        "energy_eV",
        "pitch_angle",
        "exposure",
        "pitch_angle_spectrum",
    } <= set(frame.columns)
    cached.unlink()

    cached_item = kg.esa1.energy_flux.pitch_spectrogram(
        spn.day("2008-01-01"),
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        calibration=calibration,
        pitch_bins=np.array([0.0, 90.0, 180.0]),
        cache="use",
        variant_id="constant_bx_pitch2",
        download="never",
    )

    assert cached_item.data.values.tolist() == item.data.values.tolist()


def test_kaguya_esa1_pitch_angle_spectrum_keeps_all_fill_bins_nan() -> None:
    sample_time = datetime(2008, 1, 1, 0, 0, tzinfo=UTC).timestamp()
    counts = np.full((32, 4, 16), 65535, dtype=np.uint16)
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "type": 0x01, "sensor": 0, "svs_tbl": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    fov = {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
        "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
        "pol4": np.zeros((8, 32, 4), dtype=float),
        "pol16": np.zeros((8, 32, 16), dtype=float),
    }
    data = KaguyaESA1Data(
        time=spn.day("2008-01-01"),
        calibration=PaceCalibration(fov={0: fov}),
    )
    object.__setattr__(data, "pace", pace)

    array = data.pitch_angle_spectrum(
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        pitch_bins=np.array([0.0, 90.0, 180.0]),
    ).to_xarray()

    assert np.isnan(array.values).all()


def test_kaguya_esa1_write_parquet_saves_counts_dataset(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    kg = spn.Kaguya(store=store)

    dataset = kg.esa1.load(spn.day("2008-01-01")).write_parquet(
        store,
        variable="counts",
        reduce_look="sum",
    )

    shard = dataset.root / "shards" / "part-000.parquet"

    assert dataset.root == store.normalized_path("kaguya", "esa1", "counts")
    assert shard.exists()
    assert pl.read_parquet(shard).height == 32


def test_kaguya_esa1_pipeline_run_writes_counts_dataset(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)

    result = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
        .run()
    )

    assert result.status == "complete"
    assert result.run_parameters == {
        "download": None,
        "dry_run": False,
        "mode": "create",
        "on_error": "fail",
        "only_failed": False,
        "resume": False,
    }
    assert re.match(r"^run_\d{8}T\d{6}\d{6}Z_[0-9a-f]{8}$", result.run_id)
    manifest = result.outputs[0].manifest()
    assert manifest["dataset_id"] == "kaguya.esa1.counts"
    assert manifest["provenance"]["pipeline"] == {
        "download": "missing",
        "mode": "create",
        "output_dataset": "kaguya.esa1.counts",
        "output_layer": "normalized",
        "run_id": result.run_id,
        "source": "kaguya.esa1",
        "stages": ["decode", "select_variables", "write"],
        "start": "2008-01-01T00:00:00Z",
        "stop": "2008-01-02T00:00:00Z",
    }
    assert manifest["provenance"]["variable"] == "counts"
    assert result.outputs[0].scan().collect().height == 2048
    assert result.log_path == result.outputs[0].root / "logs" / f"{result.run_id}.json"
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["run_id"] == result.run_id
    assert log["status"] == "complete"
    assert log["mode"] == "create"
    assert log["download"] == "missing"
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", log["started_at"])
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", log["finished_at"])
    started_at = datetime.fromisoformat(log["started_at"].replace("Z", "+00:00"))
    finished_at = datetime.fromisoformat(log["finished_at"].replace("Z", "+00:00"))
    assert started_at <= finished_at
    assert log["plan"]["source"] == "kaguya.esa1"
    assert log["plan"]["output_dataset"] == "kaguya.esa1.counts"
    assert log["plan"]["output_layer"] == "normalized"
    assert log["stages"] == [
        {"name": "decode", "parameters": {}},
        {"name": "select_variables", "parameters": {"names": ["counts"]}},
        {
            "name": "write",
            "parameters": {"dataset": "kaguya.esa1.counts", "layer": "normalized"},
        },
    ]
    assert [stage["name"] for stage in log["stage_logs"]] == [
        "decode",
        "select_variables",
        "write",
    ]
    assert all(stage["status"] == "complete" for stage in log["stage_logs"])
    assert all(stage["elapsed_seconds"] >= 0 for stage in log["stage_logs"])
    assert all(stage["row_count"] == 2048 for stage in log["stage_logs"])
    assert all(stage["shard_count"] == 1 for stage in log["stage_logs"])
    assert all(
        re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", stage["started_at"])
        for stage in log["stage_logs"]
    )
    assert all(
        re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", stage["finished_at"])
        for stage in log["stage_logs"]
    )
    assert log["row_count"] == 2048
    assert log["shards"][0]["row_count"] == 2048
    assert log["elapsed_seconds"] >= 0


def test_kaguya_esa1_pipeline_records_calibrate_stage(tmp_path: Path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.day("2008-01-01")

    pipe = (
        kg.esa1.pipeline(time)
        .decode()
        .calibrate("energy_flux", calibration="auto")
        .select_variables("energy_flux")
    )
    plan = pipe.plan()

    assert plan.stage_names == ("decode", "calibrate", "select_variables")
    assert plan.stages[1].parameters == {
        "name": "energy_flux",
        "calibration": "auto",
    }


def test_kaguya_esa1_pipeline_writes_energy_flux_dataset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    calibration = PaceCalibration(info={0: {"gfactor_4x16": np.full(shape, 2.0)}})
    kg = spn.Kaguya(store=store, download="never")
    monkeypatch.setattr(kg.esa1, "load_calibration", lambda *, download=None: calibration)

    result = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .calibrate("energy_flux", calibration="auto")
        .select_variables("energy_flux")
        .write("kaguya.esa1.energy_flux", layer="normalized")
        .run(download="never")
    )

    assert result.status == "complete"
    frame = result.outputs[0].scan().collect()
    assert frame.height == 2048
    assert frame.select("energy_flux").to_series().to_list()[0] == pytest.approx(
        1.0 / (1.0 * 2.0 * 0.6)
    )
    manifest = result.outputs[0].manifest()
    assert manifest["dataset_id"] == "kaguya.esa1.energy_flux"
    assert manifest["provenance"]["variable"] == "energy_flux"
    assert manifest["provenance"]["pipeline"]["stages"] == [
        "decode",
        "calibrate",
        "select_variables",
        "write",
    ]


def test_kaguya_esa1_energy_flux_endpoint_pipeline_records_default_variable(
    tmp_path: Path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.day("2008-01-01")

    pipe = kg.esa1.energy_flux.pipeline(time).calibrate(calibration="auto")
    plan = pipe.write("kaguya.esa1.energy_flux", layer="normalized").plan()

    assert plan.source == "kaguya.esa1.energy_flux"
    assert plan.stage_names == ("calibrate", "write")
    assert plan.stages[0].parameters == {
        "name": "energy_flux",
        "calibration": "auto",
    }
    assert pipe.default_variable == "energy_flux"


def test_kaguya_esa1_counts_endpoint_pipeline_writes_counts_without_select(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store, download="never")

    result = (
        kg.esa1.counts.pipeline(spn.day("2008-01-01"))
        .write("kaguya.esa1.counts", layer="normalized")
        .run(download="never")
    )

    assert result.status == "complete"
    frame = result.outputs[0].scan().collect()
    assert frame.height == 2048
    assert frame.select("counts").to_series().to_list()[0] == pytest.approx(1.0)
    assert result.plan.source == "kaguya.esa1.counts"
    assert result.plan.stage_names == ("write",)


def test_kaguya_esa1_energy_flux_endpoint_pipeline_writes_calibrated_flux(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    shape = (8, 32, 4, 16)
    calibration = PaceCalibration(info={0: {"gfactor_4x16": np.full(shape, 2.0)}})
    kg = spn.Kaguya(store=store, download="never")
    monkeypatch.setattr(kg.esa1, "load_calibration", lambda *, download=None: calibration)

    result = (
        kg.esa1.energy_flux.pipeline(spn.day("2008-01-01"))
        .calibrate(calibration="auto")
        .write("kaguya.esa1.energy_flux", layer="normalized")
        .run(download="never")
    )

    assert result.status == "complete"
    frame = result.outputs[0].scan().collect()
    assert frame.height == 2048
    assert frame.select("energy_flux").to_series().to_list()[0] == pytest.approx(
        1.0 / (1.0 * 2.0 * 0.6)
    )
    assert result.plan.source == "kaguya.esa1.energy_flux"
    assert result.plan.stage_names == ("calibrate", "write")


def test_kaguya_esa1_pipeline_write_registers_database_product(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    database = store.database("wake_events", create=True)

    result = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write(
            database.product(
                "raw_counts",
                description="ESA1 counts for wake review",
            )
        )
        .run()
    )

    assert result.status == "complete"
    assert database.metadata()["products"] == [
        {
            "name": "raw_counts",
            "dataset_id": "wake_events.raw_counts",
            "layer": "databases",
            "description": "ESA1 counts for wake review",
        }
    ]
    product = database.products()[0]
    assert product.description == "ESA1 counts for wake review"
    assert product.manifest()["dataset_id"] == "wake_events.raw_counts"
    assert product.scan().collect().height == 2048


def test_kaguya_esa1_pipeline_run_writes_quicklook_preview(tmp_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)

    result = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .quicklook(
            "counts",
            frame="SSE",
            aggregation={"mode": "native", "cadence": "raw"},
        )
        .write("kaguya.esa1.counts", layer="normalized")
        .run()
    )

    preview_root = result.outputs[0].root / "preview"
    assert (preview_root / "counts.png").exists()
    assert (preview_root / "counts.json").exists()
    assert result.outputs[1].metadata["items"] == ["counts"]
    assert result.outputs[1].metadata["metadata"]["pipeline"]["output_dataset"] == (
        "kaguya.esa1.counts"
    )
    assert result.outputs[1].metadata["metadata"]["pipeline"]["output_layer"] == "normalized"
    assert result.outputs[1].metadata["metadata"]["pipeline"]["download"] == "missing"
    assert result.outputs[1].metadata["metadata"]["pipeline"]["run_id"] == result.run_id
    assert result.outputs[1].metadata["dataset_id"] == "kaguya.esa1.counts"
    assert result.outputs[1].metadata["time_range"] == {
        "start": "2008-01-01T00:00:00Z",
        "stop": "2008-01-02T00:00:00Z",
    }
    assert result.outputs[1].metadata["frame"] == "SSE"
    assert result.outputs[1].metadata["aggregation"] == {
        "mode": "native",
        "cadence": "raw",
    }
    output_summary = result.to_dict()["outputs"]
    assert output_summary[0]["root"] == result.outputs[0].root.as_posix()
    assert output_summary[0]["manifest_path"] == result.outputs[0].manifest_path.as_posix()
    assert output_summary[1]["metadata_path"] == result.outputs[1].metadata_path.as_posix()
    assert output_summary[1]["artifacts"] == [
        {"path": artifact.path.as_posix(), "format": artifact.format}
        for artifact in result.outputs[1].artifacts
    ]
    assert output_summary[1]["metadata"]["metadata"]["pipeline"]["run_id"] == result.run_id


def test_kaguya_esa1_pipeline_run_replace_overwrites_counts_dataset(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )
    pipe.run()

    with pytest.raises(FileExistsError):
        pipe.run()

    result = pipe.run(mode="replace")

    assert result.status == "complete"
    assert result.outputs[0].catalog().height == 1
    assert result.outputs[0].scan().collect().height == 2048


def test_kaguya_esa1_pipeline_run_append_adds_counts_shard(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )
    pipe.run()

    result = pipe.run(mode="append")

    catalog = result.outputs[0].catalog()
    assert catalog.select("path").to_series().to_list() == [
        "shards/part-000.parquet",
        "shards/part-001.parquet",
    ]
    assert result.outputs[0].scan().collect().height == 4096


def test_kaguya_esa1_pipeline_run_writes_daily_partitioned_shards(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    files = (
        "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz",
        "sln-l-pace-3-pbf1-v3.0/20080102/data/IPACE_PBF1_080102_ESA1_V003.dat.gz",
    )
    for index, remote_file in enumerate(files):
        cached = store.raw_path("kaguya", "darts-pds3") / remote_file
        cached.parent.mkdir(parents=True, exist_ok=True)
        _write_type01_pbf_gzip(
            cached,
            tmp_path / f"scratch-{index}.dat",
            yyyymmdd=20080101 + index,
        )
    kg = spn.Kaguya(store=store)
    time = spn.period("2008-01-01", "2008-01-03")

    result = (
        kg.esa1.pipeline(time)
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized", partition="day")
        .run()
    )

    dataset = result.outputs[0]
    assert dataset.manifest()["partitioning"] == ["year", "month", "day"]
    catalog = dataset.catalog()
    assert catalog.select("path").to_series().to_list() == [
        "shards/year=2008/month=01/day=01/part-000.parquet",
        "shards/year=2008/month=01/day=02/part-000.parquet",
    ]
    assert catalog.select("start").to_series().to_list() == [
        "2008-01-01T00:00:00Z",
        "2008-01-02T00:00:00Z",
    ]
    assert catalog.select("row_count").to_series().to_list() == [2048, 2048]
    assert dataset.scan().collect().height == 4096
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["row_count"] == 4096
    assert [stage["shard_count"] for stage in log["stage_logs"]] == [2, 2, 2]


def test_kaguya_esa1_pipeline_streams_catalog_shards(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    files = (
        "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz",
        "sln-l-pace-3-pbf1-v3.0/20080102/data/IPACE_PBF1_080102_ESA1_V003.dat.gz",
    )
    for index, remote_file in enumerate(files):
        cached = store.raw_path("kaguya", "darts-pds3") / remote_file
        cached.parent.mkdir(parents=True, exist_ok=True)
        _write_type01_pbf_gzip(
            cached,
            tmp_path / f"stream-scratch-{index}.dat",
            yyyymmdd=20080101 + index,
        )
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.period("2008-01-01", "2008-01-03"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized", partition="day")
    )
    pipe.run()

    chunks = list(pipe.stream(partition="shard"))

    assert [chunk.height for chunk in chunks] == [2048, 2048]
    assert [chunk.select("time").head(1).to_series().to_list()[0] for chunk in chunks] == [
        datetime(2008, 1, 1, 0, 0, 8),
        datetime(2008, 1, 2, 0, 0, 8),
    ]


def test_kaguya_esa1_pipeline_run_resume_skips_complete_dataset(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )
    first = pipe.run()

    result = pipe.run(resume=True)

    assert result.status == "skipped"
    assert result.outputs[0].root == first.outputs[0].root
    assert result.outputs[0].catalog().height == 1
    assert result.outputs[0].scan().collect().height == 2048
    assert result.log_path == result.outputs[0].root / "logs" / f"{result.run_id}.json"
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["status"] == "skipped"
    assert log["mode"] == "create"
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", log["started_at"])
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", log["finished_at"])
    assert log["resume"] is True
    assert [stage["status"] for stage in log["stage_logs"]] == [
        "skipped",
        "skipped",
        "skipped",
    ]
    assert [stage["row_count"] for stage in log["stage_logs"]] == [2048, 2048, 2048]
    assert [stage["shard_count"] for stage in log["stage_logs"]] == [1, 1, 1]
    assert log["row_count"] == 2048
    assert log["shards"][0]["status"] == "complete"


def test_kaguya_esa1_pipeline_run_only_failed_skips_when_no_failed_shards(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )
    first = pipe.run()

    result = pipe.run(only_failed=True)

    assert result.status == "skipped"
    assert result.outputs[0].root == first.outputs[0].root
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["status"] == "skipped"
    assert log["only_failed"] is True
    assert log["failed_shard_count"] == 0
    assert [stage["status"] for stage in log["stage_logs"]] == [
        "skipped",
        "skipped",
        "skipped",
    ]
    assert [stage["row_count"] for stage in log["stage_logs"]] == [2048, 2048, 2048]
    assert [stage["shard_count"] for stage in log["stage_logs"]] == [1, 1, 1]


def test_kaguya_esa1_pipeline_run_only_failed_requires_existing_catalog(
    tmp_path: Path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )

    with pytest.raises(spn.DatasetNotFoundError):
        pipe.run(only_failed=True)


def test_kaguya_esa1_pipeline_run_on_error_continue_records_failed_shard(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )

    result = pipe.run(on_error="continue")

    assert result.status == "partial"
    dataset = result.outputs[0]
    assert dataset.failed_shards() == (
        {
            "path": "shards/part-000.parquet",
            "schema_version": "0.1",
            "start": "2008-01-01T00:00:00Z",
            "stop": "2008-01-02T00:00:00Z",
            "row_count": 0,
            "checksum": "",
            "status": "failed",
        },
    )
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["status"] == "partial"
    assert log["on_error"] == "continue"
    assert log["failed_shard_count"] == 1
    assert log["errors"][0]["stage"] == "load"
    assert "IPACE_PBF1_080101_ESA1_V003.dat.gz" in log["errors"][0]["message"]
    with pytest.raises(spn.DatasetNotFoundError, match="complete parquet shards"):
        dataset.scan().collect()

    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")

    replayed = pipe.run(only_failed=True)

    assert replayed.status == "complete"
    assert replayed.outputs[0].failed_shards() == ()
    assert replayed.outputs[0].scan().collect().height == 2048


def test_kaguya_esa1_pipeline_run_uses_explicit_download_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    seen_downloads = []

    def fake_load(time, *, download=None):
        seen_downloads.append(download)
        raise FileNotFoundError("missing test input")

    monkeypatch.setattr(kg.esa1, "load", fake_load)

    result = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
        .run(on_error="continue", download="always")
    )

    assert result.status == "partial"
    assert result.run_parameters["download"] == "always"
    assert seen_downloads == ["always"]


def test_kaguya_esa1_pipeline_run_only_failed_replays_failed_shards(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = store.raw_path("kaguya", "darts-pds3") / remote_file
    cached.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(cached, tmp_path / "scratch.dat")
    kg = spn.Kaguya(store=store)
    pipe = (
        kg.esa1.pipeline(spn.day("2008-01-01"))
        .decode()
        .select_variables("counts")
        .write("kaguya.esa1.counts", layer="normalized")
    )
    dataset = pipe.run().outputs[0]
    dataset.update_shard_status("shards/part-000.parquet", "failed")
    (dataset.root / "shards" / "part-000.parquet").write_bytes(b"broken shard")

    result = pipe.run(only_failed=True)

    assert result.status == "complete"
    assert result.outputs[0].root == dataset.root
    assert result.outputs[0].verify_checksums()
    assert result.outputs[0].failed_shards() == ()
    assert result.outputs[0].manifest()["provenance"]["pipeline"]["run_id"] == result.run_id
    assert result.outputs[0].catalog().select("status").to_series().to_list() == ["complete"]
    assert result.outputs[0].scan().collect().height == 2048
    log = json.loads(result.log_path.read_text(encoding="utf-8"))
    assert log["status"] == "complete"
    assert log["only_failed"] is True
    assert log["failed_shard_count"] == 0
    assert log["replayed_shard_count"] == 1


def test_pitch_cache_target_separates_settings_that_change_the_spectrum() -> None:
    settings: dict[str, object] = {
        "value": "counts",
        "magnetic_field": np.array([1.0, 0.0, 0.0]),
        "pitch_bins": "native",
        "look_frame": "SELENE_M_SPACECRAFT",
        "magnetic_frame": None,
        "min_look_bins": 1,
        "count_correction": "none",
        "product_version": "003",
    }
    calibration = PaceCalibration(fov={0: {"ene": np.zeros((2, 2))}})
    target = pitch_angle_spectrum_cache_target("ESA1", calibration=calibration, **settings)  # type: ignore[arg-type]

    same = pitch_angle_spectrum_cache_target(
        "ESA1",
        calibration=PaceCalibration(fov={0: {"ene": np.zeros((2, 2))}}),
        **settings,  # type: ignore[arg-type]
    )
    # Tables of another sensor do not change the ESA1 key.
    other_sensor = pitch_angle_spectrum_cache_target(
        "ESA1",
        calibration=PaceCalibration(
            fov={0: {"ene": np.zeros((2, 2))}, 1: {"ene": np.ones((2, 2))}}
        ),
        **settings,  # type: ignore[arg-type]
    )
    changed = [
        pitch_angle_spectrum_cache_target(
            "ESA1",
            calibration=PaceCalibration(fov={0: {"ene": np.ones((2, 2))}}),
            **settings,  # type: ignore[arg-type]
        ),
        pitch_angle_spectrum_cache_target("ESA1", calibration=None, **settings),  # type: ignore[arg-type]
        pitch_angle_spectrum_cache_target(
            "ESA1",
            calibration=calibration,
            **{**settings, "product_version": "004"},  # type: ignore[arg-type]
        ),
        pitch_angle_spectrum_cache_target(
            "ESA1",
            calibration=calibration,
            **{**settings, "count_correction": "event"},  # type: ignore[arg-type]
        ),
    ]

    assert same == target
    assert other_sensor.variant_id == target.variant_id
    assert len({target.variant_id, *(item.variant_id for item in changed)}) == 5
    assert target.dataset_id == "kaguya.esa1.counts_pitch_angle_spectrum"
    assert target.variant["efficiency"] == 0.6
    assert target.variant["pace_product_version"] == "003"
    assert target.variant["calibration"]["info"] is None


def test_kaguya_pitch_cache_reuses_same_calibration_and_separates_another(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    time = spn.day("2008-01-01")
    loads: list[object] = []

    def load(_time: object, *, calibration: object, **_kwargs: object) -> KaguyaESA1Data:
        loads.append(calibration)
        data = KaguyaESA1Data(
            time=time,
            calibration=calibration,  # type: ignore[arg-type]
            store=store,
            product_version="003",
        )
        object.__setattr__(data, "pace", _single_esa1_record_pace())
        return data

    monkeypatch.setattr(kg.esa1, "load", load)
    first_calibration = _single_esa1_fov_calibration(0.0)
    other_calibration = _single_esa1_fov_calibration(10.0)
    options: dict[str, object] = {
        "magnetic_field": np.array([1.0, 0.0, 0.0]),
        "pitch_bins": np.array([0.0, 90.0, 180.0]),
        "cache": "use",
    }

    first = kg.esa1.counts.pitch_angle_spectrum(time, calibration=first_calibration, **options)
    reused = kg.esa1.counts.pitch_angle_spectrum(time, calibration=first_calibration, **options)
    other = kg.esa1.counts.pitch_angle_spectrum(time, calibration=other_calibration, **options)

    assert len(loads) == 2
    assert loads[1] is other_calibration
    np.testing.assert_array_equal(reused.to_xarray().values, first.to_xarray().values)
    variants = store.dataset_path(
        "kaguya.esa1.counts_pitch_angle_spectrum",
        layer="features",
    ) / "variants"
    assert len(list(variants.iterdir())) == 2
    assert other.to_xarray().attrs["backend"] == pitch_module.pitch_backend()


def test_pitch_kernels_reject_native_module_without_the_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = types.ModuleType("sopran._native")
    monkeypatch.setattr(pitch_module, "_native_module", lambda: stale)

    with pytest.raises(BackendError, match="pitch_angles_deg"):
        pitch_module.pitch_angles_deg(np.zeros((2, 2)), np.zeros((2, 2)), np.ones(3))
    with pytest.raises(BackendError, match="bin_energy_pitch"):
        pitch_module._bin_energy_pitch(
            values=np.ones((32, 4)),
            pitch_deg=np.zeros((32, 4)),
            detector_bins=np.ones((32, 4), dtype=int),
            weights=np.ones((32, 4)),
            edges=np.array([0.0, 90.0, 180.0]),
            value="counts",
            min_look_bins=1,
        )


def test_pitch_spectrum_records_python_backends_without_native_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pitch_module, "_native_module", lambda: None)
    pace = replace(_single_esa1_record_pace(), backend="python")

    spectrum = pitch_module.build_pitch_angle_spectrum(
        pace=pace,
        time=spn.day("2008-01-01"),
        calibration=_single_esa1_fov_calibration(0.0),
        magnetic_field=np.array([1.0, 0.0, 0.0]),
        options=pitch_module.PitchAngleSpectrumOptions(pitch_bins=np.array([0.0, 90.0, 180.0])),
    )

    attrs = spectrum.to_xarray().attrs
    assert (attrs["backend"], attrs["pace_backend"]) == ("python", "python")
    parameters = spectrum.metadata["operations"][0]["parameters"]
    assert (parameters["backend"], parameters["pace_backend"]) == ("python", "python")


def test_kaguya_coverage_separates_calibrations_and_reuses_same_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    time = spn.period("2008-02-01", "2008-02-03")
    first_calibration = _single_esa1_fov_calibration(0.0)

    kg.esa1.energy_flux.coverage(time, calibration=first_calibration, cache="use")
    kg.esa1.energy_flux.coverage(
        time, calibration=_single_esa1_fov_calibration(10.0), cache="use"
    )
    variants = store.dataset_path(
        "kaguya.esa1.energy_flux.coverage",
        layer="features",
    ) / "variants"
    assert len(list(variants.iterdir())) == 2

    def forbidden_load(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a coverage cache hit must not reload PACE")

    monkeypatch.setattr(kg.esa1, "load", forbidden_load)
    reused = kg.esa1.energy_flux.coverage(time, calibration=first_calibration, cache="use")
    assert reused["available_source_files"].to_list() == [0, 0]


def test_kaguya_coverage_recomputes_when_raw_files_appear_locally(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    time = spn.period("2008-01-01", "2008-01-03")

    before = kg.esa1.counts.coverage(time, freq="day", cache="use")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    raw = store.raw_path("kaguya", "darts-pds3") / remote_file
    raw.parent.mkdir(parents=True)
    _write_type01_pbf_gzip(raw, tmp_path / "scratch.dat")
    after = kg.esa1.counts.coverage(time, freq="day", cache="use")

    assert before["available_source_files"].to_list() == [0, 0]
    assert after["available_source_files"].to_list() == [1, 0]


def _single_esa1_record_pace() -> PaceData:
    counts = np.zeros((32, 4, 16), dtype=np.uint16)
    counts[0, 0, 0] = 5
    counts[0, 0, 8] = 7
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    return PaceData(
        sensor=0,
        headers=(
            {
                "time": datetime(2008, 1, 1, 0, 0, 2, tzinfo=UTC).timestamp(),
                "mode": 0x14,
                "type": 0x01,
                "sensor": 0,
                "svs_tbl": 0,
                "sampl_time": 16000,
                "time_resolution": 16000,
                "data_quality": 0,
            },
        ),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )


def _single_esa1_fov_calibration(polar_offset_deg: float) -> PaceCalibration:
    return PaceCalibration(
        fov={
            0: {
                "az16": np.linspace(0.0, 360.0, 16, endpoint=False),
                "az64": np.linspace(0.0, 360.0, 64, endpoint=False),
                "ene": np.broadcast_to(np.arange(32, dtype=float), (8, 32)).copy(),
                "pol4": np.full((8, 32, 4), polar_offset_deg),
                "pol16": np.full((8, 32, 16), polar_offset_deg),
            }
        }
    )


def _write_type01_pbf(
    path: Path,
    *,
    yyyymmdd: int = 20080101,
    sensor: int = 0,
) -> None:
    file_header = bytearray(1024)
    file_header[-1] = 0xEE

    header = np.zeros(64, dtype="<u4")
    header[0] = sensor
    header[3] = 0x01
    header[5] = 16000
    header[6] = 16
    header[19] = yyyymmdd
    header[20] = 0
    header[25] = 0

    event = np.arange(16, dtype="<u4")
    counts = np.ones((32, 4, 16), dtype="<u2")
    trash = np.zeros((32, 4, 2), dtype="<u2")

    with path.open("wb") as file:
        file.write(file_header)
        file.write(header.tobytes())
        file.write(event.tobytes())
        file.write(counts.tobytes())
        file.write(trash.tobytes())


def _write_type01_pbf_gzip(
    gzip_path: Path,
    scratch_path: Path,
    *,
    yyyymmdd: int = 20080101,
    sensor: int = 0,
) -> None:
    _write_type01_pbf(scratch_path, yyyymmdd=yyyymmdd, sensor=sensor)
    with scratch_path.open("rb") as source, gzip.open(gzip_path, "wb") as target:
        target.write(source.read())


def _write_type40_pbf(
    path: Path,
    *,
    yyyymmdd: int = 20080101,
    sensor: int = 2,
) -> None:
    file_header = bytearray(1024)
    file_header[-1] = 0xEE

    header = np.zeros(64, dtype="<u4")
    header[0] = sensor
    header[3] = 0x40
    header[5] = 16000
    header[6] = 16
    header[19] = yyyymmdd
    header[20] = 0
    header[25] = 0

    event = np.arange(64, dtype="<u4").reshape(4, 16)
    counts = np.ones((4, 32, 1024), dtype="<u2")

    with path.open("wb") as file:
        file.write(file_header)
        file.write(header.tobytes())
        file.write(event.tobytes())
        file.write(counts.tobytes())
