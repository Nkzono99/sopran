from __future__ import annotations

import sys
import types

import numpy as np
import pytest

import sopran as spn
from sopran.core.availability import Availability, MissingUnit
from sopran.core.data import SopranArray
from sopran.core.matching import match
from sopran.core.positions import MOON_RADIUS_KM, Positions

xr = pytest.importorskip("xarray")


def _times(*stamps: str) -> np.ndarray:
    return np.asarray(stamps, dtype="datetime64[ns]")


def _series(
    name: str,
    times: np.ndarray,
    values: list[float] | list[list[float]],
    *,
    units: str = "nT",
    frame: str | None = None,
    schema_kwargs: dict | None = None,
    coords: dict | None = None,
    availability: Availability | None = None,
) -> SopranArray:
    array = np.asarray(values, dtype=float)
    dims = ("time",) if array.ndim == 1 else ("time", "component")
    all_coords: dict = {"time": times, **(coords or {})}
    if array.ndim == 2:
        all_coords["component"] = ["x", "y", "z"][: array.shape[1]]
    attrs = {"units": units}
    if frame is not None:
        attrs["frame"] = frame
    data = xr.DataArray(array, dims=dims, coords=all_coords, name=name, attrs=attrs)
    schema = spn.VariableSchema(name, dims, units, frame=frame, **(schema_kwargs or {}))
    return SopranArray(
        name, spn.day("2025-03-04"), schema, xr=data, availability=availability
    )


def test_nearest_match_records_source_time_offset_and_reasons() -> None:
    source = _series(
        "density",
        _times("2025-03-04T00:00:00", "2025-03-04T00:00:10", "2025-03-04T00:00:20"),
        [1.0, np.nan, 3.0],
        units="cm^-3",
    )
    reference = _times(
        "2025-03-04T00:00:01",  # nearest finite sample at 00:00:00
        "2025-03-04T00:00:10",  # only a NaN sample within 2 s
        "2025-03-04T00:00:40",  # nothing within 2 s
    )

    result = match(reference, source, tolerance="2s")

    assert list(result.reasons) == ["matched", "missing_value", "no_sample"]
    np.testing.assert_allclose(result.columns["dt_seconds"], [-1.0, 0.0, np.nan])
    np.testing.assert_allclose(result.columns["density"], [1.0, np.nan, np.nan])
    assert result.columns["source_time"][0] == np.datetime64("2025-03-04T00:00:00", "ns")
    assert np.isnat(result.columns["source_time"][2])
    assert result.metadata()["tolerance_seconds"] == 2.0
    assert result.metadata()["units"]["density"] == "cm^-3"


def test_rows_without_source_data_carry_the_sources_missing_reason() -> None:
    availability = Availability(
        spn.period("2025-03-04", "2025-03-06"),
        (MissingUnit(spn.day("2025-03-05"), "not_downloaded", "x/2025/b_20250305.cdf"),),
    )
    source = _series(
        "field",
        _times("2025-03-04T12:00:00"),
        [[1.0, 2.0, 3.0]],
        availability=availability,
    )

    result = match(
        _times("2025-03-04T12:00:00", "2025-03-04T18:00:00", "2025-03-05T06:00:00"),
        source,
        tolerance="1s",
    )

    assert list(result.reasons) == ["matched", "no_sample", "not_downloaded"]
    assert result.value_columns == ("field_x", "field_y", "field_z")
    assert result.metadata()["source"]["availability"]["reasons"] == {"not_downloaded": 1}


def test_containing_match_uses_the_integration_interval_of_the_schema() -> None:
    source = _series(
        "speed",
        _times("2025-03-04T00:00:00", "2025-03-04T01:00:00"),
        [400.0, 410.0],
        units="km/s",
        schema_kwargs={"time_reference": "interval_start", "integration_seconds": 3600.0},
    )

    result = match(
        _times("2025-03-04T00:59:59", "2025-03-04T01:30:00", "2025-03-04T02:00:00"),
        source,
        method="containing",
    )

    assert list(result.reasons) == ["matched", "matched", "no_sample"]
    np.testing.assert_allclose(result.columns["speed"][:2], [400.0, 410.0])

    unknown = _series("speed", _times("2025-03-04T00:00:00"), [1.0], units="km/s")
    with pytest.raises(ValueError, match="integration_seconds"):
        match(_times("2025-03-04T00:00:00"), unknown, method="containing")


def test_distance_to_a_landing_site_rejects_far_samples() -> None:
    site = Positions.surface_site("blue_ghost", latitude_deg=0.0, longitude_deg=0.0)
    times = _times("2025-03-04T00:00:00", "2025-03-04T00:01:00", "2025-03-04T00:02:00")
    craft = Positions(
        "probe",
        times,
        [[MOON_RADIUS_KM + 100.0, 0.0, 0.0], [MOON_RADIUS_KM + 100.0, 300.0, 0.0], [np.nan] * 3],
        frame="MOON_ME",
        origin="MOON",
    )
    source = _series("field", times, [[1.0, 0.0, 0.0]] * 3)

    result = match(
        times,
        source,
        tolerance="1s",
        reference_position=site,
        source_position=craft,
        max_distance_km=200.0,
    )

    np.testing.assert_allclose(result.columns["distance_km"][:2], [100.0, np.hypot(100.0, 300.0)])
    assert list(result.reasons) == ["matched", "beyond_distance", "no_position"]
    metadata = result.metadata()
    assert metadata["frame"] == "MOON_ME"
    assert metadata["reference_position"]["definition"] == "landing_site"
    assert metadata["reference_position"]["fixed"] is True


def test_positions_interpolate_only_across_short_gaps() -> None:
    # x grows by 1 km per second; the default limit is twice the median spacing (2 min).
    craft = Positions(
        "probe",
        _times(
            "2025-03-04T00:00:00",
            "2025-03-04T00:01:00",
            "2025-03-04T00:02:00",
            "2025-03-04T01:00:00",
        ),
        [[0.0, 0.0, 0.0], [60.0, 0.0, 0.0], [120.0, 0.0, 0.0], [3600.0, 0.0, 0.0]],
        frame="SSE",
        origin="MOON",
    )

    at = craft.at(_times("2025-03-04T00:00:30", "2025-03-04T00:30:00", "2025-03-04T02:00:00"))

    np.testing.assert_allclose(at[0], [30.0, 0.0, 0.0])
    assert np.isnan(at[1:]).all()
    widened = craft.at(_times("2025-03-04T00:30:30"), max_gap="2h")
    np.testing.assert_allclose(widened[0], [1830.0, 0.0, 0.0])


def _rotating_spice(calls: list[tuple[str, object]]) -> types.ModuleType:
    """SSE -> MOON_ME is a 90 degree rotation about z; no origin shift is needed."""

    fake = types.ModuleType("spiceypy")
    fake.furnsh = lambda _path: None  # type: ignore[attr-defined]
    fake.unload = lambda _path: None  # type: ignore[attr-defined]
    fake.utc2et = lambda _value: 0.0  # type: ignore[attr-defined]
    rotation = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])

    def pxform(source_frame: str, target_frame: str, _et: float) -> np.ndarray:
        calls.append(("pxform", (source_frame, target_frame)))
        return rotation

    fake.pxform = pxform  # type: ignore[attr-defined]
    return fake


def test_spacecraft_positions_are_converted_to_the_sites_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setitem(sys.modules, "spiceypy", _rotating_spice(calls))
    site = Positions.surface_site("site", latitude_deg=0.0, longitude_deg=-90.0)
    times = _times("2025-03-04T00:00:00")
    # (R + 50, 0, 0) in SSE becomes (0, -(R + 50), 0) in MOON_ME: 50 km above the site.
    craft = Positions("probe", times, [[MOON_RADIUS_KM + 50.0, 0.0, 0.0]], "SSE", "MOON")
    source = _series("field", times, [[1.0, 2.0, 3.0]], frame="SSE")

    result = match(
        times,
        source,
        tolerance="1s",
        reference_position=site,
        source_position=craft,
        context=spn.FrameContext(spice_kernels=("moon.bpc",)),
    )

    np.testing.assert_allclose(result.columns["distance_km"], [50.0], atol=1e-9)
    np.testing.assert_allclose(
        [result.columns[f"source_{axis}_km"][0] for axis in "xyz"],
        [0.0, -(MOON_RADIUS_KM + 50.0), 0.0],
        atol=1e-9,
    )
    assert ("pxform", ("SSE", "MOON_ME")) in calls
    assert result.metadata()["source_position"]["frame"] == "SSE"


def test_positions_from_a_position_array_keep_frame_origin_and_files() -> None:
    times = _times("2025-03-04T00:00:00", "2025-03-04T00:01:00")
    array = _series("position", times, [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], units="km", frame="SSE")

    positions = Positions.from_array(array)

    assert positions.frame == "SSE"
    assert positions.origin == "MOON"
    np.testing.assert_allclose(positions.xyz_km[1], [4.0, 5.0, 6.0])
    with pytest.raises(ValueError, match="km or m"):
        Positions.from_array(_series("b", times, [[1.0] * 3] * 2, units="nT", frame="SSE"))


def test_match_result_round_trips_through_parquet_with_its_parameters(tmp_path) -> None:
    pytest.importorskip("pyarrow")
    import json

    import pyarrow.parquet as pq

    source = _series("density", _times("2025-03-04T00:00:00"), [5.0], units="cm^-3")
    result = match(_times("2025-03-04T00:00:00"), source, tolerance="1s")

    path = result.write_parquet(tmp_path / "match.parquet")

    table = pq.read_table(path)
    assert table.column("reason").to_pylist() == ["matched"]
    stored = json.loads(table.schema.metadata[b"sopran_match"])
    assert stored["method"] == "nearest"
    assert stored["reasons"] == {"matched": 1}


def test_empty_and_all_missing_sources_give_reasons_instead_of_errors() -> None:
    times = _times("2025-03-04T00:00:00", "2025-03-04T00:00:10")
    empty = _series("density", np.empty(0, dtype="datetime64[ns]"), [], units="cm^-3")
    missing = _series("density", times, [np.nan, np.nan], units="cm^-3")

    assert list(match(times, empty, tolerance="1s").reasons) == ["no_sample", "no_sample"]
    assert list(match(times, missing, tolerance="1s").reasons) == [
        "missing_value",
        "missing_value",
    ]
    hourly = _series(
        "speed",
        np.empty(0, dtype="datetime64[ns]"),
        [],
        units="km/s",
        schema_kwargs={"time_reference": "interval_start", "integration_seconds": 60.0},
    )
    assert list(match(times, hourly, method="containing").reasons) == ["no_sample"] * 2


def test_containing_finds_a_long_interval_behind_shorter_later_ones() -> None:
    source = _series(
        "value",
        _times("2025-03-04T00:00:00", "2025-03-04T00:00:01", "2025-03-04T00:00:02"),
        [1.0, 2.0, 3.0],
        units="1",
        schema_kwargs={"time_reference": "interval_start"},
        coords={"integration_time": ("time", [100.0, 1.0, 1.0])},
    )

    targets = _times("2025-03-04T00:00:04", "2025-03-04T00:00:02.5")
    result = match(targets, source, method="containing")

    np.testing.assert_allclose(result.columns["value"], [1.0, 3.0])
    assert result.columns["source_stop"][0] == np.datetime64("2025-03-04T00:01:40", "ns")
    assert list(result.columns["source_index"]) == [0, 2]

    source.to_xarray().values[-1] = np.nan
    fallback = match(targets, source, method="containing")
    np.testing.assert_allclose(fallback.columns["value"], [1.0, 1.0])
    assert list(fallback.reasons) == ["matched", "matched"]


def test_match_store_preserves_portable_field_ephemeris_and_kernel_inputs(tmp_path):
    import json
    from dataclasses import replace

    import sopran as spn

    store = spn.Store(tmp_path / "store")
    site = Positions.surface_site("site", latitude_deg=0., longitude_deg=0.)
    times = _times("2025-03-04T00:00:00")
    field = store.raw_path("probe", "example", "field.cdf")
    field.parent.mkdir(parents=True)
    field.write_bytes(b"field")
    ephemeris = tmp_path / "orbit.cdf"
    ephemeris.write_bytes(b"position")
    kernel = tmp_path / "moon.bpc"
    kernel.write_bytes(b"kernel provenance")
    source = replace(_series("b", times, [2.], units="nT"), files=(field,))
    probe = Positions("probe", times, [[2000., 0., 0.]], "MOON_ME", "MOON",
                      source_files=(str(ephemeris),))
    result = match(times, source, tolerance="1s", reference_position=site,
                   source_position=probe, context=spn.FrameContext(spice_kernels=(kernel,)))
    manifest = result.write_dataset(store, "analysis.field_match").manifest()
    assert str(tmp_path) not in json.dumps(manifest, ensure_ascii=False).replace("\\\\", "\\")
    assert manifest["source_files"] == ["raw/probe/example/field.cdf"]
    assert {p["name"] for p in manifest["external_source_files"]} == {"orbit.cdf", "moon.bpc"}
    metadata = manifest["parameters"]["match"]
    assert metadata["source_position"]["external_source_files"][0]["checksum"]
    assert metadata["frame_context"]["external_kernels"][0]["name"] == "moon.bpc"


def test_positions_on_different_origins_are_not_subtracted() -> None:
    times = _times("2025-03-04T00:00:00")
    moon = Positions("lander", times, [[0.0, 0.0, 0.0]], frame="J2000", origin="MOON")
    earth = Positions("probe", times, [[0.0, 0.0, 0.0]], frame="J2000", origin="EARTH")
    source = _series("field", times, [[1.0, 2.0, 3.0]])

    with pytest.raises(spn.FrameTransformError, match="do not share axes and origin"):
        match(times, source, tolerance="1s", reference_position=moon, source_position=earth)


def test_a_missing_position_between_valid_ones_stays_a_gap() -> None:
    craft = Positions(
        "probe",
        _times("2025-03-04T00:00:00", "2025-03-04T00:01:00", "2025-03-04T00:02:00"),
        [[0.0, 0.0, 0.0], [np.nan] * 3, [120.0, 0.0, 0.0]],
        frame="SSE",
        origin="MOON",
    )

    assert np.isnan(craft.at(_times("2025-03-04T00:00:30", "2025-03-04T00:01:00"))).all()


def test_positions_follow_component_labels_and_reject_other_time_scales() -> None:
    times = _times("2025-03-04T00:00:00")
    shuffled = xr.DataArray(
        [[3.0, 1.0, 2.0]],
        dims=("time", "component"),
        coords={"time": times, "component": ["z", "x", "y"]},
        name="position",
        attrs={"units": "km", "frame": "SSE"},
    )
    array = SopranArray(
        "position",
        spn.day("2025-03-04"),
        spn.VariableSchema("position", ("time", "component"), "km", frame="SSE"),
        xr=shuffled,
    )

    np.testing.assert_allclose(Positions.from_array(array).xyz_km[0], [1.0, 2.0, 3.0])
    tai = _series("density", times, [1.0], units="cm^-3", schema_kwargs={"time_scale": "TAI"})
    with pytest.raises(ValueError, match="UTC"):
        match(times, tai, tolerance="1s")
    clash = _series("reason", times, [1.0], units="1")
    with pytest.raises(ValueError, match="collide"):
        match(times, clash, tolerance="1s")
