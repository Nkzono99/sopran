"""Batched KAGUYA PACE pitch-angle spectra against the per-record Python reference."""

from __future__ import annotations

import types
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest

import sopran as spn
import sopran.missions.kaguya.pitch as pitch_module
from sopran.core.errors import BackendError
from sopran.missions.kaguya.pace import PaceCalibration, PaceData, PaceRecord

DAY = spn.day("2008-01-01")
T0 = datetime(2008, 1, 1, tzinfo=UTC).timestamp()
RAMS = 3


def _info(rng: np.random.Generator, *, duplicate_sequence: bool) -> dict[str, np.ndarray]:
    info: dict[str, np.ndarray] = {}
    for key, (polar, azimuth) in (("16x64", (16, 64)), ("4x16", (4, 16))):
        shape = (RAMS, 32, polar, azimuth)
        gfactor = rng.uniform(0.5, 2.0, shape)
        gfactor[rng.random(shape) < 0.05] = 0.0
        gfactor[rng.random(shape) < 0.02] = np.nan
        info[f"gfactor_{key}"] = gfactor
        info[f"ene_{key}"] = (
            np.geomspace(0.01, 15.0, 32)[None, :, None, None] * rng.uniform(0.95, 1.05, shape)
        ).astype(np.float32)
        info[f"pol_{key}"] = rng.uniform(-80.0, 80.0, shape).astype(np.float32)
        info[f"az_{key}"] = rng.uniform(0.0, 360.0, shape).astype(np.float32)
        ene_sqno = np.zeros(shape, dtype=np.int16)
        pol_sqno = np.zeros(shape, dtype=np.int16)
        for ram in range(RAMS):
            energies = rng.permutation(32)
            polars = rng.permutation(polar)
            if duplicate_sequence and ram == 2:
                # Repeated sequence numbers leave some target cells without a
                # source (NaN) and must resolve exactly as the per-record code.
                energies[:3] = energies[3]
                polars[0] = polars[-1]
            ene_sqno[ram] = energies[:, None, None]
            pol_sqno[ram] = polars[None, :, None]
        info[f"ene_sqno_{key}"] = ene_sqno
        info[f"pol_sqno_{key}"] = pol_sqno
    return info


def _fov(rng: np.random.Generator) -> dict[str, np.ndarray]:
    return {
        "az16": np.linspace(0.0, 360.0, 16, endpoint=False).astype(np.float32),
        "az64": np.linspace(0.0, 360.0, 64, endpoint=False).astype(np.float32),
        "ene": np.broadcast_to(np.geomspace(0.01, 15.0, 32), (RAMS, 32)).astype(np.float32),
        "pol16": rng.uniform(-80.0, 80.0, (RAMS, 32, 16)),
        "pol4": rng.uniform(-80.0, 80.0, (RAMS, 32, 4)),
    }


def _calibration(*, info: bool = True, sensors: tuple[int, ...] = (0,)) -> PaceCalibration:
    rng = np.random.default_rng(11)
    return PaceCalibration(
        fov={sensor: _fov(rng) for sensor in sensors},
        info={sensor: _info(rng, duplicate_sequence=True) for sensor in sensors} if info else {},
    )


def _pace(
    records: int = 36,
    *,
    sensor: int = 0,
    seed: int = 5,
    time_offset: float = 0.0,
) -> PaceData:
    """Mixed 16x64 / 4x16 records with fill values, NaN-free raw telemetry and odd headers."""

    rng = np.random.default_rng(seed)
    headers = []
    order = []
    by_type: dict[int, list[PaceRecord]] = {}
    for index in range(records):
        small = index % 3 == 1
        polar, azimuth = (4, 16) if small else (16, 64)
        record_type = 0x01 if small else 0x00
        counts = rng.poisson(2.5, (32, polar, azimuth)).astype(np.uint16)
        counts[rng.random(counts.shape) < 0.01] = 65535
        arrays: dict[str, np.ndarray] = {"cnt": counts}
        trash = rng.poisson(1.0, (32, polar, 2)).astype(np.uint16)
        trash[0, 0, 0] = 65535
        arrays["trash"] = trash
        event = (counts.astype(float).reshape(16, -1).sum(axis=1) * 1.2).astype(np.uint32)
        event[index % 16] = np.iinfo(np.uint32).max
        arrays["event"] = event
        if index == 7:
            # Unsupported angular shape: skipped by both backends.
            arrays["cnt"] = rng.poisson(2.0, (32, 8, 64)).astype(np.uint16)
            arrays["trash"] = np.zeros((32, 8, 2), dtype=np.uint16)
        record = PaceRecord(type=record_type, index=index, arrays=arrays)
        headers.append(
            {
                "time": T0 + time_offset + 32.0 * index + 8.0,
                "mode": 0x14,
                "mode2": index % 4,
                "type": record_type,
                "sensor": sensor,
                "svs_tbl": index % RAMS,
                "sampl_time": 0 if index % 5 == 4 else 16,
                "time_resolution": 16000,
                "data_quality": 0,
            }
        )
        order.append(record)
        by_type.setdefault(record_type, []).append(record)
    return PaceData(
        sensor=sensor,
        headers=tuple(headers),
        records={key: tuple(value) for key, value in by_type.items()},
        source_files=(),
        record_order=tuple(order),
    )


def _magnetic(pace: PaceData, seed: int = 9) -> np.ndarray:
    rng = np.random.default_rng(seed)
    times = np.asarray([float(header["time"]) for header in pace.headers])
    vectors = rng.normal(size=(times.size, 3)) * 5.0
    vectors[4] = np.nan
    vectors[10] = 0.0
    return np.column_stack([times, vectors])


def _native_with_batch() -> Any:
    native = pytest.importorskip("sopran._native")
    assert callable(getattr(native, "pitch_angle_spectra_batch", None)), (
        "sopran._native is stale: rebuild it with `python -m maturin develop --release`"
    )
    return native


def _build(
    monkeypatch: pytest.MonkeyPatch,
    native: Any | None,
    **options: Any,
) -> Any:
    monkeypatch.setattr(pitch_module, "_native_module", lambda: native)
    pace = options.pop("pace", None) or _pace()
    calibration = options.pop("calibration", None) or _calibration()
    return pitch_module.build_pitch_angle_spectrum(
        pace=pace,
        time=DAY,
        calibration=calibration,
        magnetic_field=_magnetic(pace),
        options=pitch_module.PitchAngleSpectrumOptions(**options),
    )


def _assert_same_spectrum(rust: Any, python: Any) -> None:
    left = rust.to_xarray()
    right = python.to_xarray()
    assert left.dims == right.dims
    assert left.shape == right.shape
    np.testing.assert_allclose(left.values, right.values, rtol=1e-12, atol=0.0, equal_nan=True)
    assert set(left.coords) == set(right.coords)
    for name in left.coords:
        np.testing.assert_allclose(
            np.asarray(left.coords[name].values, dtype=float)
            if left.coords[name].dtype.kind in "fiu"
            else left.coords[name].values.astype("int64"),
            np.asarray(right.coords[name].values, dtype=float)
            if right.coords[name].dtype.kind in "fiu"
            else right.coords[name].values.astype("int64"),
            rtol=1e-12,
            atol=0.0,
            equal_nan=True,
            err_msg=str(name),
        )
        assert left.coords[name].dtype == right.coords[name].dtype, name
        assert left.coords[name].attrs == right.coords[name].attrs, name
    np.testing.assert_array_equal(left.coords["detector_samples"], right.coords["detector_samples"])
    assert {**left.attrs, "backend": None} == {**right.attrs, "backend": None}
    assert (left.attrs["backend"], right.attrs["backend"]) == ("rust", "python")
    left_parameters = rust.metadata["operations"][0]["parameters"]
    right_parameters = python.metadata["operations"][0]["parameters"]
    assert {**left_parameters, "backend": None} == {**right_parameters, "backend": None}


@pytest.mark.parametrize("value", ["counts", "energy_flux"])
@pytest.mark.parametrize("count_correction", ["none", "trash", "event", "event_trash"])
def test_batched_preparation_matches_record_angular_data(
    value: str,
    count_correction: str,
) -> None:
    pace = _pace()
    records = pitch_module._selected_records(pace, DAY)
    for calibration in (_calibration(), _calibration(info=False)):
        prepared: dict[int, tuple[Any, int]] = {}
        for batch in pitch_module._angular_batches(
            records,
            range(len(records)),
            pace.sensor,
            calibration,
            value=value,
            count_correction=count_correction,  # type: ignore[arg-type]
            max_cells=3 * 32 * 64,  # several batches per look grid
        ):
            for row, position in enumerate(batch.positions.tolist()):
                prepared[position] = (batch, row)
        assert 7 not in prepared  # unsupported 32x8x64 record
        assert len(prepared) == len(records) - 1
        for position, (batch, row) in prepared.items():
            record, header = records[position]
            expected = pitch_module._record_angular_data(
                record,
                header,
                pace.sensor,
                calibration,
                value=value,
                count_correction=count_correction,  # type: ignore[arg-type]
            )
            grid = batch.grid
            np.testing.assert_array_equal(batch.values[row], expected.values)
            np.testing.assert_array_equal(batch.exposure[row], expected.exposure)
            np.testing.assert_array_equal(grid.energy, expected.energy)
            np.testing.assert_array_equal(grid.theta, expected.theta)
            np.testing.assert_array_equal(grid.phi, expected.phi)
            np.testing.assert_array_equal(grid.detector_bins, expected.detector_bins)
            np.testing.assert_array_equal(grid.weights, expected.weights)
            np.testing.assert_array_equal(
                grid.energy_row, pitch_module._energy_row(expected.energy)
            )
            assert batch.integration_time_seconds[row] == expected.integration_time_seconds
            assert batch.exposure_modes[row] == expected.exposure_mode


def test_duplicate_info_sequence_leaves_unassigned_cells_nan() -> None:
    pace = _pace()
    records = pitch_module._selected_records(pace, DAY)
    batches = list(
        pitch_module._angular_batches(
            records,
            range(len(records)),
            pace.sensor,
            _calibration(),
            value="counts",
            count_correction="none",
        )
    )
    reordered = [batch for batch in batches if batch.grid.cell_source is not None]
    assert reordered
    assert any(np.any(batch.grid.cell_source < 0) for batch in reordered)  # type: ignore[operator]
    assert any(np.isnan(batch.grid.coverage).any() for batch in reordered)


@pytest.mark.parametrize("value", ["counts", "energy_flux"])
@pytest.mark.parametrize("count_correction", ["none", "event_trash"])
@pytest.mark.parametrize("min_look_bins", [1, 4, 10_000])
def test_rust_backend_matches_python_reference(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    count_correction: str,
    min_look_bins: int,
) -> None:
    native = _native_with_batch()

    rust = _build(
        monkeypatch,
        native,
        value=value,
        count_correction=count_correction,
        min_look_bins=min_look_bins,
    )
    python = _build(
        monkeypatch,
        None,
        value=value,
        count_correction=count_correction,
        min_look_bins=min_look_bins,
    )

    _assert_same_spectrum(rust, python)
    array = rust.to_xarray()
    # Records 4 (NaN field), 10 (zero field) and 7 (unsupported shape) are dropped.
    assert array.sizes["time"] == 33
    assert len(array.attrs["geometry_rejected_times_unix"]) == 2
    if min_look_bins == 10_000:
        assert np.isnan(array.values).all()
        assert np.isnan(array.coords["detector_samples"].values).all()
    else:
        assert np.isfinite(array.values).any()


def test_rust_backend_matches_python_with_fov_only_calibration_and_native_bins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = _native_with_batch()
    calibration = _calibration(info=False)

    rust = _build(monkeypatch, native, calibration=calibration, pitch_bins="native")
    python = _build(monkeypatch, None, calibration=calibration, pitch_bins="native")

    _assert_same_spectrum(rust, python)
    assert rust.to_xarray().sizes["pitch_angle"] == 32
    assert rust.to_xarray().coords["exposure"].attrs["mode"] == "relative"


def test_native_kernel_matches_reference_binning_per_record() -> None:
    native = _native_with_batch()
    rng = np.random.default_rng(3)
    records, energies, looks = 6, 32, 64
    theta = rng.uniform(-80.0, 80.0, (energies, looks))
    phi = rng.uniform(0.0, 360.0, (energies, looks))
    detector = (rng.random((energies, looks)) > 0.1).astype(np.int64)
    detector[:, -8:] = 0  # padding of a smaller angular shape
    weights = rng.uniform(0.1, 1.0, (energies, looks))
    weights[0, 0] = np.nan
    values = rng.poisson(3.0, (records, energies, looks)).astype(float)
    values[rng.random(values.shape) < 0.05] = np.nan
    exposure = rng.uniform(-0.1, 2.0, (records, energies, looks))
    exposure[rng.random(exposure.shape) < 0.05] = np.nan
    magnetic = rng.normal(size=(records, 3))
    edges = np.array([0.0, 30.0, 75.0, 90.0, 150.0, 180.0])

    for value in ("counts", "energy_flux"):
        for min_look_bins in (1, 2, 5):
            spectrum, summed, samples = native.pitch_angle_spectra_batch(
                values, exposure, magnetic, theta, phi, detector, weights, edges, value,
                min_look_bins,
            )
            assert spectrum.shape == summed.shape == samples.shape == (records, energies, 5)
            for record in range(records):
                pitch = native.pitch_angles_deg(theta, phi, magnetic[record])
                np.testing.assert_array_equal(
                    native.pitch_angles_deg_batch(theta, phi, magnetic)[record], pitch
                )
                arguments = dict(
                    values=values[record],
                    pitch_deg=pitch,
                    detector_bins=detector,
                    edges=edges,
                    min_look_bins=min_look_bins,
                )
                np.testing.assert_array_equal(
                    spectrum[record],
                    native.bin_energy_pitch(
                        values[record], pitch, detector, weights, edges, value, min_look_bins
                    ),
                )
                np.testing.assert_allclose(
                    summed[record],
                    pitch_module._bin_energy_pitch_exposure(
                        exposure=exposure[record], **arguments
                    ),
                    rtol=1e-12,
                    equal_nan=True,
                )
                np.testing.assert_array_equal(
                    samples[record],
                    pitch_module._bin_energy_pitch_detector_samples(
                        exposure=exposure[record], **arguments
                    ),
                )


def test_native_kernel_leaves_records_without_a_field_nan() -> None:
    native = _native_with_batch()
    theta = np.zeros((2, 3))
    phi = np.array([[0.0, 90.0, 180.0]] * 2)
    ones = np.ones((3, 2, 3))
    magnetic = np.array([[0.0, 0.0, 0.0], [np.nan, 1.0, 0.0], [1.0, 0.0, 0.0]])
    spectrum, exposure, samples = native.pitch_angle_spectra_batch(
        ones, ones, magnetic, theta, phi, np.ones((2, 3), dtype=np.int64), np.ones((2, 3)),
        np.array([0.0, 60.0, 120.0, 180.0]), "counts", 1,
    )
    assert np.isnan(spectrum[:2]).all() and np.isnan(exposure[:2]).all()
    assert np.isnan(samples[:2]).all()
    np.testing.assert_array_equal(spectrum[2], [[1.0, 1.0, 1.0]] * 2)
    assert np.isnan(native.pitch_angles_deg_batch(theta, phi, magnetic)[:2]).all()
    with pytest.raises(ValueError, match="strictly increasing"):
        native.pitch_angle_spectra_batch(
            ones, ones, magnetic, theta, phi, np.ones((2, 3), dtype=np.int64), np.ones((2, 3)),
            np.array([0.0, 90.0, 90.0]), "counts", 1,
        )


def test_combined_and_aligned_builders_match_python_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = _native_with_batch()
    calibration = _calibration(sensors=(0, 1))
    paces = [_pace(sensor=0, seed=21), _pace(sensor=1, seed=22, time_offset=3.0)]
    # Samples every 2 s keep both sensors' record times within the 8 s geometry gap.
    times = T0 + 2.0 * np.arange(600)
    magnetic = np.column_stack([times, np.random.default_rng(4).normal(size=(times.size, 3))])
    results = {}
    for backend, module in (("rust", native), ("python", None)):
        monkeypatch.setattr(pitch_module, "_native_module", lambda module=module: module)
        combined = pitch_module.build_combined_pitch_angle_spectrum(
            paces=paces,
            time=DAY,
            calibration=calibration,
            magnetic_field=magnetic,
            options=pitch_module.PitchAngleSpectrumOptions(count_correction="trash"),
        )
        aligned = pitch_module.build_aligned_pitch_angle_spectra(
            paces=paces,
            time=DAY,
            calibration=calibration,
            magnetic_field=magnetic,
        )
        results[backend] = (combined, aligned)

    rust_combined, rust_aligned = results["rust"]
    python_combined, python_aligned = results["python"]
    assert rust_combined.to_xarray().sizes["time"] > 0
    np.testing.assert_allclose(
        rust_combined.to_xarray().values, python_combined.to_xarray().values,
        rtol=1e-12, equal_nan=True,
    )
    np.testing.assert_allclose(
        rust_combined.to_xarray().coords["exposure"].values,
        python_combined.to_xarray().coords["exposure"].values,
        rtol=1e-12, equal_nan=True,
    )
    assert rust_aligned.keys() == python_aligned.keys()
    for sensor in rust_aligned:
        assert rust_aligned[sensor].to_xarray().sizes["time"] > 0
        _assert_same_spectrum(rust_aligned[sensor], python_aligned[sensor])


@pytest.mark.parametrize("backend", ["rust", "python"])
def test_missing_telemetry_raises_in_record_order_for_both_backends(
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    native = _native_with_batch() if backend == "rust" else None
    pace = _pace()
    # Record 4 has no usable field, so its missing trash is never needed;
    # record 5 is the first eligible record without telemetry.
    for index in (4, 5):
        del pace.record_order[index].arrays["trash"]
    pace.record_order[6].arrays["event"] = np.zeros((2, 16), dtype=np.uint32)

    with pytest.raises(ValueError, match="trash count correction requires PACE trash telemetry"):
        _build(monkeypatch, native, pace=pace, count_correction="event_trash")
    with pytest.raises(ValueError, match=r"16-bin event vector per record, received \(2, 16\)"):
        _build(monkeypatch, native, pace=pace, count_correction="event")
    spectrum = _build(monkeypatch, native, pace=pace, count_correction="none")
    assert spectrum.to_xarray().sizes["time"] == 33


def test_stale_extension_without_the_batch_kernel_raises_backend_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = types.ModuleType("sopran._native")
    stale.pitch_angles_deg = lambda *args: None  # type: ignore[attr-defined]
    stale.bin_energy_pitch = lambda *args: None  # type: ignore[attr-defined]

    with pytest.raises(BackendError, match="pitch_angle_spectra_batch"):
        _build(monkeypatch, stale)


def test_backend_is_recorded_without_native_module(monkeypatch: pytest.MonkeyPatch) -> None:
    spectrum = _build(monkeypatch, None)

    assert spectrum.to_xarray().attrs["backend"] == "python"
    assert spectrum.metadata["operations"][0]["parameters"]["backend"] == "python"
