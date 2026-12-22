# Explorer 35

Explorer 35 (AIMP-E) orbited the Moon from July 1967 to June 1973 and measured the magnetic field and the solar wind around it. Install `sopran[explorer35]` to read the restored yearly ASCII tables served by NASA SPDF, at the provider's times. [Explorer 35 at SPDF](https://spdf.gsfc.nasa.gov/pub/data/explorer/explorer35/)

```python
import sopran as spn

view = spn.view(time=spn.period("1967-10-01T00:00", "1967-10-02T00:00"))
field = view.explorer35.mag.magnetic_field.load()
density = view.explorer35.plasma.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
```

| Endpoint under `view.explorer35` | Provider table | Dimensions | Units and frame |
|---|---|---|---|
| `mag.magnetic_field` | GSFC magnetometer 81.92-s averages (`exp35_mag<year>.txt`) | time, component | nT, GSE |
| `mag.magnetic_field_magnitude` | Same | time | nT |
| `orbit.position_sse` | Same | time, component | km, Moon-centered SSE |
| `orbit.position_gse` | Same | time, component | km, Earth-centered GSE |
| `plasma.ion_density` | MIT plasma probe 3-min values (`explorer35_3min_plasma<year>.txt`) | time | cm⁻³ |
| `plasma.velocity` | Same | time, component | km/s, GSE |
| `plasma.flow_speed` | Same | time | km/s |
| `plasma.thermal_speed` | Same | time | km/s |

The source files are the yearly tables in SPDF's `gsfc_magnetometer/82s_mag_data_ascii/` and `plasma_probe/3-min_interplanetary_plasma_param/`. The Store keeps them under `raw/explorer35/nasa-spdf/`, preserving the archive's directories. A load reads a whole yearly table and crops it to the selected time. [Store sharing](../guide/store-sync.md)

Column positions and meanings follow each folder's `aareadme.txt`. In the field table the `data_quality` coordinate is the provider's quality flag (0 is best); nothing is removed automatically. According to the provider, the flag describes the spacecraft clock readings, not the field values. The 1972 table has no record with flag 0 (only 1 and 3), so selecting `data_quality == 0` removes all of 1972. Values filled with nines (such as `999.999` for missing positions in the plasma table) become NaN.

## Positions

The tables give positions in Earth radii (GSE) and lunar radii (SSE). SOPRAN converts them to km with a lunar radius of 1737.4 km and an Earth radius of 6371.2 km, and records the conversion in the `conversion` attribute. The provider does not state the radii it used. `view.explorer35.positions()` builds Moon-centered positions (`Positions`) from `orbit.position_sse` for matching with ARTEMIS and surface observations.

## Times and availability

Times in the field table mark the start of each 81.92-s average (UTC). The schema's `time_reference` is `interval_start` and `integration_seconds` is 81.92. The plasma table does not say where in the interval its times lie, so it has no `time_reference`.

`plan()` returns the yearly files a load reads and their Store status without network access. Intervals without data are kept in `data.missing` with a reason. `outside_coverage` marks intervals outside 1967-07-19 to 1972-02-23 for the field and positions and outside 1967-07-25 to 1968-07-03 for the plasma (NASA SPASE records). Intervals without records in a table give `no_records`.
