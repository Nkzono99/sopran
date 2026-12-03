from __future__ import annotations

import pytest

import sopran as spn


def test_region_contains_longitude_across_zero_boundary() -> None:
    region = spn.Region(lon=(350, 10), lat=(-5, 5), body="moon")

    assert region.crosses_lon_boundary is True
    assert region.lon_span == 20.0
    assert region.contains_lon(355)
    assert region.contains_lon(-5)
    assert region.contains(5, 0)
    assert not region.contains(20, 0)
    assert not region.contains(355, 8)


def test_region_contains_longitude_after_domain_conversion() -> None:
    region = spn.Region(lon=(350, 10), lat=(-5, 5), body="moon").to_lon_domain(
        "-180_180"
    )

    assert region.lon == (-10.0, 10.0)
    assert region.crosses_lon_boundary is False
    assert region.lon_span == 20.0
    assert region.contains_lon(355)
    assert region.contains_lon(-5)
    assert not region.contains_lon(20)


def test_region_accepts_minus180_180_domain_alias() -> None:
    region = spn.Region(lon=(350, 10), lat=(-5, 5), body="moon").to_lon_domain(
        "minus180_180"
    )

    assert region.lon_domain == "-180_180"
    assert region.lon == (-10.0, 10.0)
    assert region.contains_lon(355)
    assert region.to_metadata()["lon_domain"] == "-180_180"


def test_region_constructor_normalizes_longitudes_to_domain() -> None:
    region = spn.Region(lon=(-10, 10), lat=(-5, 5), body="moon", lon_domain="0_360")

    assert region.lon == (350.0, 10.0)
    assert region.crosses_lon_boundary is True
    assert region.lon_span == 20.0
    assert region.contains_lon(355)
    assert region.contains_lon(-5)
    assert region.to_metadata()["lon"] == [350.0, 10.0]


def test_region_records_longitude_direction_metadata() -> None:
    default_region = spn.Region(lon=(120, 160), lat=(-45, -10), body="moon")
    west_positive = spn.Region(
        lon=(120, 160),
        lat=(-45, -10),
        body="moon",
        lon_direction="west_positive",
    )

    assert default_region.lon_direction == "east_positive"
    assert default_region.to_metadata()["lon_direction"] == "east_positive"
    assert west_positive.lon_direction == "west_positive"
    assert west_positive.to_metadata()["lon_direction"] == "west_positive"

    with pytest.raises(ValueError, match="lon_direction"):
        spn.Region(
            lon=(120, 160),
            lat=(-45, -10),
            body="moon",
            lon_direction="north_positive",
        )


def test_region_records_latitude_type_metadata() -> None:
    default_region = spn.Region(lon=(120, 160), lat=(-45, -10), body="moon")
    planetographic = spn.Region(
        lon=(120, 160),
        lat=(-45, -10),
        body="moon",
        lat_type="planetographic",
    )

    assert default_region.lat_type == "planetocentric"
    assert default_region.to_metadata()["lat_type"] == "planetocentric"
    assert planetographic.lat_type == "planetographic"
    assert planetographic.to_metadata()["lat_type"] == "planetographic"

    with pytest.raises(ValueError, match="lat_type"):
        spn.Region(
            lon=(120, 160),
            lat=(-45, -10),
            body="moon",
            lat_type="geodetic",
        )


def _raster(values, *, lon, lat) -> spn.RasterLayer:
    return spn.RasterLayer(values, lon=lon, lat=lat, product="p", variable="v", source="fixture")


def test_raster_sample_returns_nan_for_missing_positions() -> None:
    np = pytest.importorskip("numpy")
    layer = _raster([[1.0, 2.0], [3.0, 4.0]], lon=[10.5, 11.5], lat=[1.5, 0.5])

    assert np.isnan(layer.sample(lat=np.nan, lon=10.5))
    assert np.isnan(layer.sample(lat=1.5, lon=np.nan))
    sampled = layer.sample(lat=[1.5, np.nan], lon=[10.5, 11.5])
    assert sampled[0] == 1.0
    assert np.isnan(sampled[1])


def test_raster_sample_returns_nan_outside_the_cells() -> None:
    np = pytest.importorskip("numpy")
    layer = _raster([[1.0, 2.0], [3.0, 4.0]], lon=[10.5, 11.5], lat=[1.5, 0.5])

    assert layer.sample(lat=1.99, lon=11.99) == 2.0
    assert layer.sample(lat=0.0, lon=10.0) == 3.0
    assert np.isnan(layer.sample(lat=2.1, lon=10.5))
    assert np.isnan(layer.sample(lat=-0.1, lon=10.5))
    assert np.isnan(layer.sample(lat=1.5, lon=9.9))
    assert np.isnan(layer.sample(lat=1.5, lon=190.0))


def test_raster_sample_has_no_longitude_edge_on_a_global_grid() -> None:
    np = pytest.importorskip("numpy")
    layer = _raster(np.ones((1, 720)), lon=np.arange(0.25, 360.0, 0.5), lat=[0.25])

    np.testing.assert_array_equal(layer.sample(lat=0.25, lon=[0.0, 359.99, -0.01, 720.1]), 1.0)
