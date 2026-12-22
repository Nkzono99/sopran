"""Tiled Moon surface products: tile lookup, PDS3 tile reading and mosaicking.

The providers (JAXA DARTS, imbrium.mit.edu) are not contacted. Tiles are synthetic
PDS3 label + image pairs on the real tile names, with a coarse grid in place of the
real 4096 or 512 pixels per degree so that whole tiles stay small. Their labels keep
the structure of the real ones: KAGUYA TC gives pixel centres on the tile edges and a
``DUMMY`` value, SLDEM2015 nests ``^IMAGE`` in an ``UNCOMPRESSED_FILE`` object.
"""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import numpy as np
import pytest

import sopran as spn
from sopran.bodies.moon import tiled
from sopran.bodies.moon.tiled import (
    TILED_SURFACE_SOURCES,
    TiledSurfaceSource,
    kaguya_tc_dtm_map_files,
    sldem2015_512_files,
)
from sopran.core import DatasetNotFoundError, DecodeError
from sopran.maps.pds3_image import read_pds3_map_label
from sopran.maps.tiles import TileBounds, TileGrid

pytest.importorskip("pvl")

PPD = 4  # pixels per degree of the synthetic grids


def height(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Synthetic topography in metres, smooth and distinct at every pixel."""

    return 1000.0 * lat + 3.0 * np.mod(lon, 360.0)


def write_tile(
    directory: Path,
    files: tiled.TileFiles,
    tile: TileBounds,
    *,
    product: str = "tc",
    ppd: int = PPD,
    missing_at: tuple[int, int] | None = None,
    lines: int | None = None,
) -> None:
    """Write a PDS3 label and image for ``tile`` under ``directory`` (the provider root).

    ``product="tc"`` follows the KAGUYA TC DTM MAP labels (16-bit metres, first pixel
    centred on the tile's north-west corner), ``"sldem"`` the SLDEM2015 labels (32-bit
    kilometres with the reference radius as ``OFFSET``, pixel edges on the tile edges).
    """

    rows = int(round((tile.lat_max - tile.lat_min) * ppd))
    columns = int(round((tile.lon_max - tile.lon_min) * ppd))
    centre = 0.0 if product == "tc" else 0.5
    lat = tile.lat_max - (np.arange(rows) + centre) / ppd
    lon = tile.lon_min + (np.arange(columns) + centre) / ppd
    metres = height(lat[:, None], lon[None, :])
    name = files.data.rsplit("/", 1)[-1]
    if product == "tc":
        data = np.round(metres / 0.5).astype(">i2")  # 0.5 m steps
        dummy = -9999
        image_object = f"""  BANDS = 1
  SAMPLE_TYPE = MSB_INTEGER
  SAMPLE_BITS = 16
  UNIT = "METER"
  SCALING_FACTOR = 0.5
  OFFSET = 0.0
  DUMMY = {dummy}"""
        head = f'RECORD_TYPE = "UNDEFINED"\n^IMAGE = ("{name}", 1 <BYTES>)'
        tail = ""
        system = "PLANETOCENTRIC"
        bounds = (tile.lat_max, tile.lat_min + 1 / ppd, tile.lon_min, tile.lon_max - 1 / ppd)
        centre_lon = 0.0
    else:
        data = (metres / 1000.0).astype("<f4")
        dummy = -3.4028226550889045e38
        image_object = f"""  SAMPLE_TYPE = PC_REAL
  SAMPLE_BITS = 32
  UNIT = KILOMETER
  SCALING_FACTOR = 1
  OFFSET = 1737.4
  MISSING_CONSTANT = {dummy}"""
        head = f"""OBJECT = UNCOMPRESSED_FILE
FILE_NAME = "{name}"
RECORD_TYPE = FIXED_LENGTH
FILE_RECORDS = {rows}
RECORD_BYTES = {columns * 4}
^IMAGE = "{name}"
"""
        tail = "END_OBJECT = UNCOMPRESSED_FILE"
        system = "MEAN EARTH/POLAR AXIS OF DE421"
        bounds = (tile.lat_max, tile.lat_min, tile.lon_min, tile.lon_max)
        centre_lon = 180.0
    if missing_at is not None:
        data[missing_at] = dummy
    image_path = directory / files.data
    image_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(data.tobytes())
    label = f"""PDS_VERSION_ID = "PDS3"
{head}
OBJECT = IMAGE
  LINES = {lines if lines is not None else rows}
  LINE_SAMPLES = {columns}
{image_object}
END_OBJECT = IMAGE
{tail}
OBJECT = IMAGE_MAP_PROJECTION
  MAP_PROJECTION_TYPE = "SIMPLE CYLINDRICAL"
  COORDINATE_SYSTEM_NAME = "{system}"
  POSITIVE_LONGITUDE_DIRECTION = "EAST"
  A_AXIS_RADIUS = 1737.4 <km>
  MAP_RESOLUTION = {ppd} <pixel/deg>
  MAXIMUM_LATITUDE = {bounds[0]:.6f} <deg>
  MINIMUM_LATITUDE = {bounds[1]:.6f} <deg>
  WESTERNMOST_LONGITUDE = {bounds[2]:.6f} <deg>
  EASTERNMOST_LONGITUDE = {bounds[3]:.6f} <deg>
  CENTER_LATITUDE = 0.0 <deg>
  CENTER_LONGITUDE = {centre_lon} <deg>
  LINE_PROJECTION_OFFSET = {tile.lat_max * ppd - centre}
  SAMPLE_PROJECTION_OFFSET = {(centre_lon - tile.lon_min) * ppd - centre}
END_OBJECT = IMAGE_MAP_PROJECTION
END
"""
    (directory / files.label).write_text(label, encoding="ascii")


@pytest.fixture
def coarse_tc(monkeypatch: pytest.MonkeyPatch) -> TiledSurfaceSource:
    """KAGUYA TC DTM MAP with its real tile names on a 4 pixel/deg grid."""

    source = replace(
        TILED_SURFACE_SOURCES["kaguya.tc.dtm_map_v2"],
        grid=replace(TILED_SURFACE_SOURCES["kaguya.tc.dtm_map_v2"].grid, pixels_per_degree=PPD),
    )
    monkeypatch.setitem(TILED_SURFACE_SOURCES, "kaguya.tc.dtm_map_v2", source)
    return source


def provider_root(store: spn.Store, source: TiledSurfaceSource) -> Path:
    return store.raw_path("moon", source.provider)


# Tile names and tile lookup.


@pytest.mark.parametrize(
    ("tile", "name", "volume"),
    [
        (TileBounds(-3, 0, 0, 3), "DTM_MAP_02_N00E000S03E003SC", "lon000"),
        (TileBounds(0, 3, 0, 3), "DTM_MAP_02_N03E000N00E003SC", "lon000"),
        (TileBounds(-90, -87, 0, 3), "DTM_MAP_02_S87E000S90E003SC", "lon000"),
        (TileBounds(57, 60, 357, 360), "DTM_MAP_02_N60E357N57E360SC", "lon357"),
    ],
)
def test_kaguya_tc_dtm_map_tile_names_follow_the_darts_archive(
    tile: TileBounds, name: str, volume: str
) -> None:
    files = kaguya_tc_dtm_map_files(tile)

    assert files.data == f"sln-l-tc-5-dtm-map-v2.0/{volume}/data/{name}.img"
    assert files.label == f"sln-l-tc-5-dtm-map-v2.0/{volume}/data/{name}.lbl"
    assert files.name == name


@pytest.mark.parametrize(
    ("tile", "name"),
    [
        (TileBounds(0, 30, 0, 45), "SLDEM2015_512_00N_30N_000_045_FLOAT"),
        (TileBounds(30, 60, 315, 360), "SLDEM2015_512_30N_60N_315_360_FLOAT"),
        (TileBounds(-30, 0, 45, 90), "SLDEM2015_512_30S_00S_045_090_FLOAT"),
        (TileBounds(-60, -30, 180, 225), "SLDEM2015_512_60S_30S_180_225_FLOAT"),
    ],
)
def test_sldem2015_tile_names_follow_the_imbrium_listing(tile: TileBounds, name: str) -> None:
    files = sldem2015_512_files(tile)

    assert files.data == f"DATA/SLDEM2015/TILES/FLOAT_IMG/{name}.IMG"
    assert files.label == f"DATA/SLDEM2015/TILES/FLOAT_IMG/{name}.LBL"


def test_tile_grid_lists_the_tiles_a_region_overlaps() -> None:
    grid = TileGrid(pixels_per_degree=4096, tile_lat_deg=3.0, tile_lon_deg=3.0)

    assert grid.tiles(spn.Region(lon=(3.2, 3.6), lat=(-1.4, -1.1))) == (TileBounds(-3, 0, 3, 6),)
    # Touching a tile edge does not pull in the neighbour.
    assert grid.tiles(spn.Region(lon=(3, 6), lat=(0, 3))) == (TileBounds(0, 3, 3, 6),)
    assert grid.tiles(spn.Region(lon=(2.5, 3.5), lat=(-0.5, 0.5))) == (
        TileBounds(0, 3, 0, 3),
        TileBounds(0, 3, 3, 6),
        TileBounds(-3, 0, 0, 3),
        TileBounds(-3, 0, 3, 6),
    )
    # Across longitude 0, in either longitude domain.
    expected = (TileBounds(0, 3, 0, 3), TileBounds(0, 3, 357, 360))
    assert grid.tiles(spn.Region(lon=(359, 1), lat=(1, 2))) == expected
    assert grid.tiles(spn.Region(lon=(-1, 1), lat=(1, 2), lon_domain="-180_180")) == expected


def test_tile_grid_stays_inside_the_product_coverage() -> None:
    grid = TileGrid(512, 30.0, 45.0, lat_coverage=(-60.0, 60.0))

    assert grid.tiles(spn.Region(lon=(10, 20), lat=(55, 70))) == (TileBounds(30, 60, 0, 45),)
    assert grid.tiles(spn.Region(lon=(10, 20), lat=(65, 70))) == ()
    window = grid.window(spn.Region(lon=(10, 10.01), lat=(59.99, 70)))
    assert window.lat.max() < 60.0


def test_tile_grid_window_uses_global_pixel_centres() -> None:
    grid = TileGrid(PPD, 3.0, 3.0)

    window = grid.window(spn.Region(lon=(359.5, 0.5), lat=(-0.5, 0.5)))

    assert window.lon_domain == "-180_180"
    np.testing.assert_allclose(window.lon, [-0.375, -0.125, 0.125, 0.375])
    np.testing.assert_allclose(window.lat, [0.375, 0.125, -0.125, -0.375])
    strided = grid.window(spn.Region(lon=(0, 3), lat=(0, 3)), stride=4)
    np.testing.assert_allclose(strided.lon, [0.125, 1.125, 2.125])


def test_gridline_window_gives_each_edge_pixel_to_one_tile() -> None:
    grid = TileGrid(PPD, 3.0, 3.0, registration="gridline")
    tile = TileBounds(0, 3, 357, 360)
    region = spn.Region(lon=(357, 360), lat=(0, 3))

    window = grid.window(region)

    assert grid.tiles(region) == (tile,)
    np.testing.assert_allclose(window.lat, 3.0 - np.arange(12) / PPD)
    np.testing.assert_allclose(window.lon % 360.0, 357.0 + np.arange(12) / PPD)
    whole_tile = slice(0, 12, 1)
    assert grid.tile_slices(tile, window) == (whole_tile,) * 4
    whole = grid.window(spn.Region(lon=(-180, 180), lat=(-90, 90), lon_domain="-180_180"))
    assert whole.shape == grid.global_shape
    assert (whole.lat[0], whole.lat[-1]) == (90.0, -90.0 + 1 / PPD)


# PDS3 tile reading.


@pytest.mark.parametrize(
    ("product", "registration", "first_centre", "label_values"),
    [("tc", "projection_offset", 0.0, "height"), ("sldem", "bounding_box", 0.5, "radius")],
)
def test_pds3_map_label_gives_geometry_and_scaled_values(
    tmp_path: Path, product: str, registration: str, first_centre: float, label_values: str
) -> None:
    tile = TileBounds(-3, 0, 6, 9)
    files = tiled.TileFiles("t.img", "t.lbl")
    write_tile(tmp_path, files, tile, product=product, missing_at=(0, 0))

    image = read_pds3_map_label(tmp_path / "t.lbl")

    assert (image.lines, image.samples) == (12, 12)
    assert (image.data_file, image.data_offset) == ("t.img", 0)
    assert image.pixel_registration == registration
    np.testing.assert_allclose(image.lat_centres, 0.0 - (np.arange(12) + first_centre) / PPD)
    np.testing.assert_allclose(image.lon_centres, 6.0 + (np.arange(12) + first_centre) / PPD)
    values = image.read(tmp_path / "t.img", slice(0, 4), slice(2, 12, 3))
    assert values.shape == (4, 4)
    whole = image.read(tmp_path / "t.img")
    assert np.isnan(whole[0, 0]) and np.isnan(whole).sum() == 1
    metres, derived = tiled._to_height_m(values, image)
    expected = height(image.lat_centres[0:4, None], image.lon_centres[None, 2:12:3])
    np.testing.assert_allclose(metres, expected, atol=0.3)
    assert derived == {"label_values": label_values, "reference_radius_km": 1737.4}


def test_pds3_reader_refuses_a_truncated_image(tmp_path: Path) -> None:
    files = tiled.TileFiles("t.img", "t.lbl")
    write_tile(tmp_path, files, TileBounds(0, 3, 0, 3))
    image_path = tmp_path / "t.img"
    image_path.write_bytes(image_path.read_bytes()[:10])

    with pytest.raises(DecodeError, match="shorter than its label"):
        read_pds3_map_label(tmp_path / "t.lbl").read(image_path)


# Loading through moon.dem.


def test_moon_dem_plan_lists_label_and_image_of_each_tile(tmp_path: Path) -> None:
    moon = spn.Moon(store=spn.Store(tmp_path), download="never")
    region = spn.Region(lon=(2.5, 3.5), lat=(-0.5, 0.5))

    plan = moon.dem.plan(source="kaguya.tc.dtm_map", region=region)

    assert plan.dataset_id == "moon.dem"
    assert len(plan.files) == 8
    assert [item.role for item in plan.files[:2]] == ["label", "data"]
    assert plan.files[1].provider_path == (
        "sln-l-tc-5-dtm-map-v2.0/lon000/data/DTM_MAP_02_N03E000N00E003SC.img"
    )
    assert plan.files[1].url == (
        "https://data.darts.isas.jaxa.jp/pub/pds3/"
        "sln-l-tc-5-dtm-map-v2.0/lon000/data/DTM_MAP_02_N03E000N00E003SC.img"
    )
    assert plan.files[1].raw_path == (
        "raw/moon/darts-pds3/sln-l-tc-5-dtm-map-v2.0/lon000/data/DTM_MAP_02_N03E000N00E003SC.img"
    )
    assert {item.status for item in plan.files} == {"remote"}
    assert "kaguya.tc.dtm_map_v2" in moon.dem.sources()
    with pytest.raises(ValueError, match="region"):
        moon.dem.plan(source="kaguya.tc.dtm_map_v2")


def test_moon_dem_load_mosaics_tiles_and_crops_to_the_region(
    tmp_path: Path, coarse_tc: TiledSurfaceSource
) -> None:
    store = spn.Store(tmp_path)
    root = provider_root(store, coarse_tc)
    region = spn.Region(lon=(1.6, 4.4), lat=(-1.1, 2.1))
    for tile in coarse_tc.tiles(region):
        write_tile(root, coarse_tc.tile_files(tile), tile)

    dem = spn.Moon(store=store).dem.load(
        source="kaguya.tc.dtm_map_v2", region=region, download="never"
    )

    np.testing.assert_allclose(dem.lat, 90.0 - np.arange(352, 365) / PPD)
    np.testing.assert_allclose(dem.lon, np.arange(7, 18) / PPD)
    np.testing.assert_allclose(dem.values, height(dem.lat[:, None], dem.lon[None, :]), atol=0.3)
    assert dem.units == "m"
    assert dem.source == "kaguya.tc.dtm_map_v2"
    assert dem.frame == "MOON_ME"
    assert dem.missing == ()
    assert len(dem.metadata["tiles"]) == 4
    assert dem.metadata["height"] == {"label_values": "height", "reference_radius_km": 1737.4}
    assert dem.metadata["labels"][0]["coordinate_system"] == "PLANETOCENTRIC"
    assert dem.metadata["pixel_registration"] == "gridline"
    assert dem.metadata["region"]["lat"] == [-1.1, 2.1]
    assert all(path.startswith("raw/moon/darts-pds3/") for path in dem.metadata["source_files"])
    assert dem.sample(lat=0.25, lon=3.25) == pytest.approx(float(height(0.25, 3.25)), abs=0.3)


def test_moon_dem_load_across_longitude_zero_and_with_stride(
    tmp_path: Path, coarse_tc: TiledSurfaceSource
) -> None:
    store = spn.Store(tmp_path)
    root = provider_root(store, coarse_tc)
    region = spn.Region(lon=(358, 2), lat=(0.5, 2.5))
    for tile in coarse_tc.tiles(region):
        write_tile(root, coarse_tc.tile_files(tile), tile)
    moon = spn.Moon(store=store, download="never")

    dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region)
    coarse = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, stride=2)

    assert dem.metadata["tiles"] == ["DTM_MAP_02_N03E000N00E003SC", "DTM_MAP_02_N03E357N00E360SC"]
    assert dem.lon[0] == pytest.approx(-2.0) and dem.lon[-1] == pytest.approx(1.75)
    assert np.all(np.diff(dem.lon) > 0)
    np.testing.assert_allclose(dem.values, height(dem.lat[:, None], dem.lon[None, :]), atol=0.3)
    np.testing.assert_allclose(coarse.values, dem.values[::2, ::2])
    assert coarse.metadata["pixels_per_degree"] == PPD / 2


def test_moon_dem_load_reports_missing_tiles_and_keeps_nan(
    tmp_path: Path, coarse_tc: TiledSurfaceSource
) -> None:
    store = spn.Store(tmp_path)
    root = provider_root(store, coarse_tc)
    region = spn.Region(lon=(2, 4), lat=(1, 2))
    present = TileBounds(0, 3, 0, 3)
    write_tile(root, coarse_tc.tile_files(present), present, missing_at=(5, 10))
    moon = spn.Moon(store=store, download="never")

    with pytest.warns(UserWarning, match="not_downloaded|not in the Store"):
        dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region)

    east = dem.lon >= 3
    assert np.isnan(dem.values[:, east]).all()
    assert np.isfinite(dem.values[:, ~east]).sum() == dem.values[:, ~east].size - 1
    assert [unit.reason for unit in dem.missing] == ["not_downloaded"]
    assert dem.missing[0].provider_path.endswith("DTM_MAP_02_N03E003N00E006SC.img")
    with pytest.raises(DatasetNotFoundError, match="no data"):
        moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, missing="error")
    with pytest.raises(DatasetNotFoundError, match="download='missing'"):
        moon.dem.load(source="kaguya.tc.dtm_map_v2", region=spn.Region(lon=(4, 5), lat=(1, 2)))


def test_moon_dem_load_downloads_tiles_and_records_not_in_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, coarse_tc: TiledSurfaceSource
) -> None:
    from sopran.core import archive

    distributed = tmp_path / "provider"
    region = spn.Region(lon=(2, 4), lat=(1, 2))
    tile = TileBounds(0, 3, 0, 3)
    write_tile(distributed, coarse_tc.tile_files(tile), tile)
    calls: list[str] = []

    def fetch(url: str, **_kwargs: object) -> BytesIO:
        calls.append(url)
        path = distributed / url.removeprefix(coarse_tc.base_url)
        if not path.is_file():
            raise HTTPError(url, 404, "Not Found", {}, None)  # type: ignore[arg-type]
        response = BytesIO(path.read_bytes())
        response.headers = {}  # type: ignore[attr-defined]
        return response

    monkeypatch.setattr(archive, "urlopen", fetch)
    store = spn.Store(tmp_path / "store")
    moon = spn.Moon(store=store)

    with pytest.warns(UserWarning, match="provider has no file"):
        dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, download="missing")

    assert [unit.reason for unit in dem.missing] == ["not_in_archive"]
    files = coarse_tc.tile_files(tile)
    assert calls[:2] == [coarse_tc.base_url + files.label, coarse_tc.base_url + files.data]
    # The absent tile's image is not requested once its label is missing.
    assert len(calls) == 3
    manifest = store.raw_file(store.raw_path("moon", "darts-pds3", files.data)).manifest()
    assert manifest["provider_path"] == files.data
    plan = moon.dem.plan(source="kaguya.tc.dtm_map_v2", region=region)
    assert [item.status for item in plan.files[:2]] == ["local", "local"]

    paths = moon.dem.download_tiles(
        source="kaguya.tc.dtm_map_v2", region=spn.Region(lon=(1, 2), lat=(1, 2))
    )
    assert paths == (store.raw_path("moon", "darts-pds3", files.data),)


def test_moon_dem_load_guards_memory_and_checks_labels(
    tmp_path: Path, coarse_tc: TiledSurfaceSource
) -> None:
    store = spn.Store(tmp_path)
    root = provider_root(store, coarse_tc)
    tile = TileBounds(0, 3, 0, 3)
    region = spn.Region(lon=(0.5, 2.5), lat=(0.5, 2.5))
    moon = spn.Moon(store=store, download="never")

    with pytest.raises(ValueError, match="stride=3"):
        moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, max_pixels=10)
    write_tile(root, coarse_tc.tile_files(tile), tile, lines=11)
    with pytest.raises(DecodeError, match="does not describe"):
        moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region)
    with pytest.raises(ValueError, match="download_tiles"):
        moon.dem.download(source="kaguya.tc.dtm_map_v2")
    with pytest.raises(ValueError, match="path="):
        moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, path=tmp_path / "x.img")


def test_moon_dem_tiled_source_uses_the_view_region(
    tmp_path: Path, coarse_tc: TiledSurfaceSource
) -> None:
    store = spn.Store(tmp_path / "data")
    region = spn.Region(lon=(1.0, 1.5), lat=(1.0, 1.5))
    tile = TileBounds(0, 3, 0, 3)
    write_tile(provider_root(store, coarse_tc), coarse_tc.tile_files(tile), tile)
    view = spn.Project(tmp_path, store=store).view(region=region, download="never")

    dem = view.moon.dem.load(source="kaguya.tc.dtm_map_v2")

    assert dem.shape == (2, 2)
    guide = view.moon.dem.acquisition_guide(source="kaguya.tc.dtm_map_v2", language="en")
    assert "download_tiles" in guide.markdown
    assert "SELENE(KAGUYA) TC team" in guide.markdown


def test_sldem2015_tiles_are_a_dem_source(tmp_path: Path) -> None:
    moon = spn.Moon(store=spn.Store(tmp_path), download="never")

    plan = moon.dem.plan(
        source="lro.lola.sldem2015_tiles", region=spn.Region(lon=(40, 50), lat=(-5, 5))
    )

    names = [item.provider_path.rsplit("/", 1)[-1] for item in plan.files if item.role == "data"]
    assert names == [
        "SLDEM2015_512_00N_30N_000_045_FLOAT.IMG",
        "SLDEM2015_512_00N_30N_045_090_FLOAT.IMG",
        "SLDEM2015_512_30S_00S_000_045_FLOAT.IMG",
        "SLDEM2015_512_30S_00S_045_090_FLOAT.IMG",
    ]
    assert plan.files[1].url.startswith("https://imbrium.mit.edu/DATA/SLDEM2015/TILES/FLOAT_IMG/")


def test_sldem2015_tiles_load_heights_from_radii(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = TILED_SURFACE_SOURCES["lro.lola.sldem2015_512ppd_tiles"]
    source = replace(source, grid=replace(source.grid, pixels_per_degree=PPD))
    monkeypatch.setitem(TILED_SURFACE_SOURCES, source.source_id, source)
    store = spn.Store(tmp_path)
    region = spn.Region(lon=(44, 46), lat=(-1, 1))
    for tile in source.tiles(region):
        write_tile(provider_root(store, source), source.tile_files(tile), tile, product="sldem")

    dem = spn.Moon(store=store, download="never").dem.load(source=source.source_id, region=region)

    np.testing.assert_allclose(dem.lat, 1.0 - (np.arange(8) + 0.5) / PPD)
    np.testing.assert_allclose(dem.values, height(dem.lat[:, None], dem.lon[None, :]), atol=0.3)
    assert dem.metadata["pixel_registration"] == "area"


@pytest.mark.network
@pytest.mark.parametrize("source_id", sorted(TILED_SURFACE_SOURCES))
def test_real_tile_labels_match_the_tile_grid(tmp_path: Path, source_id: str) -> None:
    """Fetch one real label per product (a few kB) and check it against the grid."""

    source = TILED_SURFACE_SOURCES[source_id]
    tile = TileBounds(0.0, source.grid.tile_lat_deg, 0.0, source.grid.tile_lon_deg)
    files = source.tile_files(tile)
    result = source.archive(spn.Store(tmp_path)).resolve(files.label, download="missing")
    assert result.path is not None, result.reason

    image = read_pds3_map_label(result.path)

    tiled._check_label(source, tile, image)
    image_name = files.data.rsplit("/", 1)[-1].lower()
    assert image.data_file is None or image.data_file.lower() == image_name
    # KAGUYA TC marks pixels without data with DUMMY = -9999; SLDEM2015 has no such value.
    assert image.missing_values == ((-9999.0,) if source_id == "kaguya.tc.dtm_map_v2" else ())
