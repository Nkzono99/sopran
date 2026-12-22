# High-Resolution DEM Tiles

High-resolution lunar topography such as the KAGUYA Terrain Camera DTM and SLDEM2015 is distributed as latitude/longitude tiles rather than one global file.
Choose a tiled product with `source=` on `moon.dem` and pass `region=`. SOPRAN fetches only the tiles that overlap the region, reads only the part of each tile inside the region, and joins them into one map.

```python
import sopran as spn

moon = spn.moon
region = spn.Region(lon=(3.2, 3.6), lat=(-1.4, -1.1), body="moon")

dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region)
dem.sample(lat=-1.25, lon=3.4)
```

## Products

| `source` | Content | Grid | Tiles | Distributor |
|---|---|---|---|---|
| `kaguya.tc.dtm_map_v2` (`kaguya.tc.dtm_map`) | DTM mosaic from KAGUYA Terrain Camera stereo images (SLN-L-TC-5-DTM-MAP-V2.0) | 4096 pixel/deg (about 7.4 m at the equator), global | 3°×3°, about 288 MB each, 7200 tiles | [JAXA DARTS](https://darts.isas.jaxa.jp/en/datasets/sln-l-tc-5-dtm-map-v2.0) |
| `lro.lola.sldem2015_512ppd_tiles` (`lro.lola.sldem2015_tiles`) | Floating-point tiles of SLDEM2015 (LOLA merged with KAGUYA Terrain Camera) | 512 pixel/deg (about 59 m), up to ±60° latitude | 30°×45°, about 1.4 GB each, 32 tiles | [NASA PGDA](https://pgda.gsfc.nasa.gov/products/54) (imbrium.mit.edu) |

As with the other `moon.dem` sources, the returned values are heights in metres above the reference radius (the label's `A_AXIS_RADIUS`, or 1737.4 km when it is absent).
The frame is recorded as `MOON_ME`, and the label's `COORDINATE_SYSTEM_NAME` is kept in `metadata["labels"]` of the result.

KAGUYA Terrain Camera DTM is the first product because it covers the whole Moon at a uniform resolution of about 10 m and comes from DARTS, the same distributor as other KAGUYA observations.
SLDEM2015 tiles are the second product and show that the same machinery handles products with a different grid and tile size.

## How loading works

`plan()` returns the label (`role="label"`) and image (`role="data"`) of each tile that overlaps the region, together with whether each file is local, in a shared Store, or at the distributor. It does not contact the distributor.

```python
plan = moon.dem.plan(source="kaguya.tc.dtm_map_v2", region=region)
[(item.role, item.status, item.raw_path) for item in plan.files]
```

`load()` works in this order.

1. Select the tiles that overlap the region on the grid. Regions that cross 0° or 360° longitude are handled, and a neighbouring tile that only touches the region's edge is not selected.
2. Following the download policy (default `missing`), fetch missing labels and images into `raw/moon/<provider>/<distributor path>`. If a tile's label is absent at the distributor, its image is not requested.
3. Read the PDS3 label (with `pvl`) for lines, samples, sample type, `SCALING_FACTOR`, `OFFSET`, the missing value (`MISSING_CONSTANT`, or `DUMMY` for TC) and extent, and check that it matches the tile grid SOPRAN expects. A mismatch raises `DecodeError`.
4. Open the image with `numpy.memmap` and read only the rows and columns inside the region. Even with tiles of hundreds of MB to 1.4 GB, only the region is loaded into memory.
5. Place each tile's values on the global pixel-centre grid. Areas of missing tiles stay NaN, and the reason is recorded in `dem.availability`.

```python
dem = moon.dem.load(source="kaguya.tc.dtm_map_v2", region=region, missing="warn")
dem.missing          # missing tiles and reasons (not_downloaded, not_in_archive)
dem.metadata["tiles"], dem.metadata["source_files"]
```

| Argument | Default | Meaning |
|---|---|---|
| `region=` | the View's region | Required. A lunar `spn.Region` (east-positive, planetocentric latitude) |
| `stride=` | `1` | Take one pixel in every n. Thinning is done on the global grid, so positions do not shift at tile boundaries |
| `max_pixels=` | `100_000_000` | Upper limit on assembled pixels (about 0.8 GB in float64). Exceeding it stops with a suggested `stride=` |
| `missing=` | `"warn"` | When some tiles are absent: `"warn"` warns, `"error"` raises `DatasetNotFoundError`, `"empty"` does nothing |
| `download=` | session policy | `never`, `missing` or `always` |
| `store=` | session Store | Store holding the tiles |

KAGUYA Terrain Camera DTM has 4096 pixel/deg, so reading a 3°×3° region at full resolution gives about 150 million pixels, which exceeds the default limit.
For wide areas, thin the grid with `stride=` or use SLDEM2015 or the global LOLA DEM.

To fetch tiles ahead of time, use `download_tiles()`. It returns image paths and fetches the labels too.

```python
paths = moon.dem.download_tiles(source="kaguya.tc.dtm_map_v2", region=region)
```

`moon.dem.download(source=...)` is for single-file products and cannot be used with tiled products.

## Pixel positions

| `source` | First pixel of a tile | `metadata["pixel_registration"]` |
|---|---|---|
| `kaguya.tc.dtm_map_v2` | Centred on the tile's north and west edges | `gridline` |
| `lro.lola.sldem2015_512ppd_tiles` | Edges on the tile's north and west edges (centre half a pixel inside) | `area` |

TC DTM labels give the latitude and longitude of the corner pixels' centres (the distributor's LISM format description, version 1.3).
`dem.lat` and `dem.lon` are pixel centres for both products.
For the TC DTM, pixels on the region's south and east edges are left out, so a region with the bounds of one tile needs that tile only.
TC DTM pixels without data (`DUMMY = -9999`) are NaN. In tiles near the poles they can exceed 70% of the pixels.

## File placement

| `source` | Store location | Example |
|---|---|---|
| `kaguya.tc.dtm_map_v2` | `raw/moon/darts-pds3/sln-l-tc-5-dtm-map-v2.0/lonNNN/data/` | `DTM_MAP_02_N03E000N00E003SC.img` and `.lbl` (north-west corner, then south-east corner) |
| `lro.lola.sldem2015_512ppd_tiles` | `raw/moon/mit-imbrium/DATA/SLDEM2015/TILES/FLOAT_IMG/` | `SLDEM2015_512_00N_30N_000_045_FLOAT.IMG` and `.LBL` (south, north, west, east edges) |

Tiles are placed with the distributor's directory layout, so tiles obtained by other means work when put at the same paths. `path=` is not supported.

## Adding another tiled product

Describe the product with `sopran.bodies.moon.tiled.TiledSurfaceSource` and add it to `TILED_SURFACE_SOURCES` and `SURFACE_SOURCES["dem"]`.
You decide the distributor (`provider`, `base_url`), the global grid (resolution, tile size and latitude coverage of `TileGrid`), and the function that builds the distributor path from a tile's extent (`tile_files`).
The image format is read from the label, so reading is shared for any PDS3 simple-cylindrical image.
`sopran-env-check --sources` checks the connection to the label of the first tile of each product.

## Limitations

- Loading was checked against two real tiles: the TC DTM at longitude 0–3° and latitude 0–3° (share of missing pixels and height statistics match its label), and the SLDEM2015 tile covering the same area. The label of every other tile is checked against the grid when it is loaded. Run `python -m pytest -m network tests/bodies/moon/test_moon_tiles.py` to check each product's first label.
- TC DTM positions are not registered to the LOLA frame. At six places in three tiles, the same terrain was offset from SLDEM2015 by about 30 to 300 m horizontally, in directions that differ between tiles, and TC DTM heights were 14 to 27 m higher. To overlay LOLA or LRO observations, use SLDEM2015 or register the tile first.
- Supported images are PDS3 simple-cylindrical with one band and no line prefix or suffix bytes. Polar stereographic tiles (KAGUYA `...PS`) are not supported.
- Non-height tiled products such as KAGUYA Terrain Camera orthoimages (TCO_MAP) have no entry point yet.
- Regions wider than 360° in longitude, or reading the whole Moon at once, are not intended uses.

## Sources

- KAGUYA Terrain Camera DTM: [SELENE DTM map (DARTS)](https://darts.isas.jaxa.jp/en/datasets/sln-l-tc-5-dtm-map-v2.0). The ISAS/JAXA [data policy](https://www.isas.jaxa.jp/en/researchers/data-policy/) asks for an acknowledgement such as "We thank the SELENE(KAGUYA) TC team and the SELENE Data Archive for providing the SELENE(KAGUYA) data."
- SLDEM2015: Barker et al. (2016), Icarus 273, 346–355, [NASA PGDA](https://pgda.gsfc.nasa.gov/products/54).
