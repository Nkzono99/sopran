# LRO Diviner surface temperature

`spn.moon.surface_temperature` reads bolometric brightness temperature (K) for a region and local time from the LRO Diviner Global Cumulative Products (GCP).

```python
import sopran as spn

region = spn.Region(lon=(60, 63), lat=(17, 19))
temperature = spn.view(region=region).moon.surface_temperature
plan = temperature.plan(local_time_hours=12)
layer = temperature.load(local_time_hours=12)
layer.sample(lat=18.56, lon=61.81)
```

The result is a `RasterLayer` on a 0.5° latitude–longitude grid. `local_time_hours` is in [0, 24) and selects the 15-minute bin containing the value.
For example, 12 selects [12:00, 12:15), and the result records the centre at 12.125 hours and both bin edges.
Use east-positive longitude and planetocentric latitude.
For a region crossing the longitude cut, SOPRAN chooses the domain that leaves fewer cells outside the region. The result records the domain in `layer.metadata["lon_domain"]`.
When the region is split in both domains, the raster keeps its 0.5° spacing and fills intervening cells outside the region with NaN.

SOPRAN retrieves the source tables for latitude bands intersecting the region from NASA PDS. Each band is about 156 MB, stored under `raw/moon/pds-diviner/`.
Use `plan()` to inspect the file list and `download="never"` to use files already in the Store.
The archive's invalid and unknown constants, `-9998` and `-9999`, become NaN.

GCP maps aggregate observations from July 2009 through April 2015. Use surface position and local time to attach this background to individual spacecraft observations.

## RDR observation times and footprints

```python
time = spn.period("2025-03-03T00:00:01", "2025-03-03T00:00:02")
rdr = spn.view(time=time).moon.diviner_rdr
samples = rdr.load(channel=5, missing="error")
```

`diviner_rdr` returns an `xarray.Dataset` of detector records on a `sample` axis, with `time` (UTC), `c` (channel), `det` (detector) and MOON_ME footprint coordinates `clat` and `clon`.
`tb` gives dimensionless relative solar radiance for channels 1–2 and brightness temperature (K) for channels 3–9. Check the unit for each record in `tb_units`.
`radiance` is the observed radiance. The product retains `qca`, `qge` and `qmi` quality flags and maps `-9999` to NaN.
`sclk` preserves the archive string with integer seconds and a 16-bit tick counter separated by a dot.
Use `region=` or a `View` region to select footprints. The reader stores ten-minute ZIP products under `raw/moon/pds-diviner-rdr/`.

[NASA PDS Diviner](https://pds-geosciences.wustl.edu/missions/lro/diviner.htm)
