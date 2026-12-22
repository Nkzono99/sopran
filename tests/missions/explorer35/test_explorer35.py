from __future__ import annotations

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive
from sopran.core.positions import MOON_RADIUS_KM
from sopran.missions.explorer35.mission import EARTH_RADIUS_KM, MAG_FIELDS, read_table


def _mag_line(
    doy: int,
    hour: int,
    minute: int,
    second: int,
    field: tuple[float, float, float],
    *,
    year: int = 1967,
    magnitude: float = 5.75,
    quality: int = 0,
    gse: tuple[float, float, float] = (45.749, -41.702, -4.490),
    sse: tuple[float, float, float] = (-3.507, -4.117, 0.495),
) -> str:
    """One record in the layout of the exp35_mag<YYYY>.txt README (47 fields)."""

    return (
        f"{year:4d}{doy:4d}{hour:3d}{minute:3d}{second:3d}"
        f"{magnitude:7.2f}{0.31:7.2f}"
        + "".join(f"{value:8.2f}" for value in field)
        + "".join(f"{value:7.2f}" for value in (0.32, 0.30, 0.10))
        + f"{0.6:7.1f}{231.1:7.1f}"
        + f"{-4.19:8.2f}{-1.56:8.2f}"
        + "".join(f"{value:8.3f}" for value in gse)
        + f"{-37.241:8.3f}{-19.284:8.3f}"
        + "".join(f"{value:8.3f}" for value in sse)
        + f"{2.16:7.2f}{41.09:7.2f}"
        + "".join(f"{value:7.1f}" for value in (1.7, -1.5, 1.6, -1.2))
        + f"{5:4d}"
        + "".join(f"{value:8.2f}" for value in (-3.60, 4.47, -0.20))
        + "".join(f"{value:7.2f}" for value in (0.32, 0.30, 0.10))
        + f"{-1.9:7.1f}{128.9:7.1f}"
        + f"{4:4d}{quality:3d}{9:3d}{12:3d}{16:3d}{513725:8d}{4:2d}"
    )


def _plasma_line(
    doy: int,
    hour: int,
    minute: int,
    second: int,
    *,
    density: float = 1.4,
    position: str = "  55.845  11.740  -4.850  -3.423   0.418   0.815",
) -> str:
    """One record in the layout of the explorer35_3min_plasma<YYYY>.txt README."""

    return (
        f"{1968:4d}{doy:4d}{hour:3d}{minute:3d}{second:3d}"
        f"{density:6.1f}{24:4d}{369:6d}{-4.3:6.1f}{-2.8:6.1f}{-367:6d}{-27:6d}{-18:6d}" + position
    )


def _write(store: spn.Store, relative: str, lines: list[str]):
    path = store.raw_path("explorer35", "nasa-spdf", *relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def _mag_year(store: spn.Store) -> None:
    _write(
        store,
        "gsfc_magnetometer/82s_mag_data_ascii/exp35_mag1967.txt",
        [
            _mag_line(274, 0, 1, 22, (-3.60, -4.47, 0.06), quality=1),
            _mag_line(274, 0, 0, 0, (1.0, 2.0, 3.0)),
            _mag_line(275, 0, 0, 0, (9.0, 8.0, 7.0)),
        ],
    )


def test_explorer35_mag_records_follow_the_readme_layout(tmp_path) -> None:
    path = _write(
        spn.Store(tmp_path),
        "x/exp35_mag1972.txt",
        [_mag_line(13, 0, 12, 15, (-3.60, -4.47, 0.06), year=1972, quality=1)],
    )
    line = path.read_text().splitlines()[0]

    assert len(line.split()) == 47
    assert line.startswith(
        "1972  13  0 12 15   5.75   0.31   -3.60   -4.47    0.06   0.32   0.30   0.10"
    )
    times, values, quality = read_table(path, MAG_FIELDS[0])
    assert times.astype("datetime64[s]").astype(str).tolist() == ["1972-01-13T00:12:15"]
    np.testing.assert_allclose(values, [[-3.60, -4.47, 0.06]])
    assert quality is not None and quality.tolist() == [1.0]


def test_explorer35_field_is_sorted_cropped_and_keeps_the_quality_flag(tmp_path) -> None:
    store = spn.Store(tmp_path)
    _mag_year(store)
    mission = spn.Explorer35(store=store, download="never")
    window = spn.period("1967-10-01T00:00", "1967-10-02T00:00")

    field = mission.mag.magnetic_field.load(window)
    data = field.to_xarray()

    assert data.dims == ("time", "component")
    assert data.component.values.tolist() == ["x", "y", "z"]
    assert data.time.values.astype("datetime64[s]").astype(str).tolist() == [
        "1967-10-01T00:00:00",
        "1967-10-01T00:01:22",
    ]
    np.testing.assert_allclose(data.values, [[1.0, 2.0, 3.0], [-3.60, -4.47, 0.06]])
    assert data.data_quality.values.tolist() == [0.0, 1.0]
    assert data.attrs["frame"] == "GSE"
    assert data.attrs["time_reference"] == "interval_start"
    assert field.missing == ()
    magnitude = mission.mag.magnetic_field_magnitude.load(window).to_xarray()
    np.testing.assert_allclose(magnitude.values, [5.75, 5.75])


def test_explorer35_positions_are_converted_to_km_and_moon_centered(tmp_path) -> None:
    store = spn.Store(tmp_path)
    _mag_year(store)
    mission = spn.Explorer35(store=store, download="never")
    window = spn.day("1967-10-01")

    sse = mission.orbit.position_sse.load(window).to_xarray()
    gse = mission.orbit.position_gse.load(window).to_xarray()
    positions = mission.positions(window)

    np.testing.assert_allclose(sse.values[0], np.array([-3.507, -4.117, 0.495]) * MOON_RADIUS_KM)
    np.testing.assert_allclose(gse.values[0], np.array([45.749, -41.702, -4.49]) * EARTH_RADIUS_KM)
    assert "lunar radii" in sse.attrs["conversion"]
    assert positions.origin == "MOON"
    assert len(positions.times) == 2


def test_explorer35_plasma_marks_nines_as_missing(tmp_path) -> None:
    store = spn.Store(tmp_path)
    _write(
        store,
        "plasma_probe/3-min_interplanetary_plasma_param/explorer35_3min_plasma1968.txt",
        [
            _plasma_line(1, 0, 28, 5),
            _plasma_line(2, 20, 20, 33, density=2.7, position=" 999.999" * 6),
        ],
    )
    plasma = spn.Explorer35(store=store, download="never").plasma
    window = spn.period("1968-01-01", "1968-01-03")

    density = plasma.ion_density.load(window).to_xarray()
    velocity = plasma.velocity.load(window).to_xarray()

    np.testing.assert_allclose(density.values, [1.4, 2.7])
    np.testing.assert_allclose(velocity.values[0], [-367, -27, -18])
    assert plasma.flow_speed.load(window).to_xarray().values.tolist() == [369.0, 369.0]
    assert plasma.thermal_speed.load(window).to_xarray().values.tolist() == [24.0, 24.0]
    assert "time_reference" not in density.attrs
    path = store.raw_path(
        "explorer35",
        "nasa-spdf",
        "plasma_probe",
        "3-min_interplanetary_plasma_param",
        "explorer35_3min_plasma1968.txt",
    )
    lines = path.read_text().splitlines()
    from sopran.missions.explorer35.mission import _numbers

    assert np.isnan(_numbers(lines, (63, 71))).tolist() == [False, True]


def test_explorer35_plan_and_missing_reasons_without_network(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(archive, "urlopen", lambda *a, **k: pytest.fail("network"))
    mission = spn.Explorer35(store=spn.Store(tmp_path), download="never")
    time = spn.period("1972-02-20", "1972-03-01")
    field = mission.mag.magnetic_field

    plan = field.plan(time)
    loaded = field.load(time)

    assert [item.status for item in plan.files] == ["unavailable", "remote"]
    assert plan.files[1].url == (
        "https://spdf.gsfc.nasa.gov/pub/data/explorer/explorer35/"
        "gsfc_magnetometer/82s_mag_data_ascii/exp35_mag1972.txt"
    )
    assert [unit.reason for unit in loaded.missing] == ["outside_coverage", "not_downloaded"]
    assert loaded.to_xarray().shape == (0, 3)
    across = mission.plasma.ion_density.load(spn.period("1967-12-31", "1968-01-02"))
    assert [unit.reason for unit in across.missing] == ["not_downloaded", "not_downloaded"]
    with pytest.raises(spn.DatasetNotFoundError, match="exp35_mag1972"):
        field.load(time, missing="error")
    with pytest.raises(ValueError, match="explorer35.plasma.velocity requires a time range"):
        mission.plasma.velocity.load()


def test_explorer35_years_without_records_in_the_window_are_reported(tmp_path) -> None:
    store = spn.Store(tmp_path)
    _mag_year(store)
    loaded = spn.Explorer35(store=store, download="never").mag.magnetic_field.load(
        spn.day("1967-11-01")
    )

    assert [unit.reason for unit in loaded.missing] == ["no_records"]
    assert loaded.to_xarray().shape == (0, 3)


def test_explorer35_guides_and_top_level_load(tmp_path) -> None:
    store = spn.Store(tmp_path)
    _mag_year(store)
    mission = spn.Explorer35()

    assert mission.guide().url == "https://nkzono99.github.io/sopran/data/explorer35/"
    assert mission.guide(language="en").url == (
        "https://nkzono99.github.io/sopran/en/data/explorer35/"
    )
    assert "| magnetic_field | time, component | nT |" in mission.mag.guide().to_markdown()
    assert "view.explorer35.plasma.velocity" in mission.plasma.velocity.example().to_markdown()
    assert set(mission.endpoints()) == {
        "mag.magnetic_field",
        "mag.magnetic_field_magnitude",
        "orbit.position_sse",
        "orbit.position_gse",
        "plasma.ion_density",
        "plasma.velocity",
        "plasma.flow_speed",
        "plasma.thermal_speed",
    }
    loaded = spn.load(
        "explorer35.mag.magnetic_field", spn.day("1967-10-01"), store=store, download="never"
    )
    assert loaded.to_xarray().shape == (2, 3)


@pytest.mark.network
def test_real_spdf_explorer35_tables_load_and_replay_offline(tmp_path) -> None:
    store = spn.Store(tmp_path / "store")
    time = spn.period("1972-01-13T00:00", "1972-01-13T06:00")
    mission = spn.Explorer35(store=store, download="missing")
    for endpoint in (mission.mag.magnetic_field, mission.orbit.position_sse):
        acquired = endpoint.load(time, missing="error")
        assert acquired.xr.sizes["time"] > 0
        assert np.isfinite(acquired.xr).any()
        assert acquired.xr.identical(endpoint.load(time, download="never").xr)
    plasma = mission.plasma.ion_density.load(spn.day("1968-01-01"), missing="error")
    assert plasma.xr.sizes["time"] > 0
