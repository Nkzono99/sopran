# DSCOVR MAG and Faraday Cup

DSCOVR observes the solar wind near the Sun–Earth L1 point. Install `sopran[dscovr]` to read 1-second MAG magnetic fields, 1-minute Faraday Cup proton moments and the predicted positions of the spacecraft and the Moon, at the provider's times. [NASA CDAWeb dataset descriptions](https://cdaweb.gsfc.nasa.gov/misc/NotesD.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2017-09-07T00:00", "2017-09-07T06:00"))
field = view.dscovr.mag.magnetic_field.load()
density = view.dscovr.fc.proton_density.load()
good = density.where(density.to_xarray().data_quality == 0)
spn.stack(field.lines(components="xyz"), good.line()).plot()
```

| Endpoint under `view.dscovr` | Provider dataset | CDF variable | Dimensions | Units and frame |
|---|---|---|---|---|
| `mag.magnetic_field` | `DSCOVR_H0_MAG` | `B1GSE` | time, component | nT, GSE |
| `mag.magnetic_field_magnitude` | `DSCOVR_H0_MAG` | `B1F1` | time | nT |
| `mag.magnetic_field_rtn` | `DSCOVR_H0_MAG` | `B1RTN` | time, component (r, t, n) | nT, RTN |
| `fc.proton_density` | `DSCOVR_H1_FC` | `Np` | time | cm⁻³ |
| `fc.velocity` | `DSCOVR_H1_FC` | `V_GSE` | time, component | km/s, GSE |
| `fc.thermal_speed` | `DSCOVR_H1_FC` | `THERMAL_SPD` | time | km/s |
| `fc.proton_temperature` | `DSCOVR_H1_FC` | `THERMAL_TEMP` | time | K |
| `orbit.spacecraft_position` | `DSCOVR_ORBIT_PRE` | `GSE_POS` | time, component | km, Earth-centered GSE |
| `orbit.moon_position` | `DSCOVR_ORBIT_PRE` | `MOON_GSE_POS` | time, component | km, Earth-centered GSE |

The Store keeps the daily NASA SPDF CDFs (`h0/mag/`, `h1/faraday_cup/`, `orbit/pre_or/`) under `raw/dscovr/nasa-spdf/`, preserving the archive's directories. [Store sharing](../guide/store-sync.md)

CDF fill values become NaN. MAG keeps `FLAG1` (0 is good) and the Faraday Cup keeps `DQF` (0 good, 1 bad) as the `data_quality` coordinate; nothing is removed automatically. Apply a quality selection explicitly as in the example.

`thermal_speed` is the most probable thermal speed in a direction roughly perpendicular to the Sun direction, and `proton_temperature` is derived from the same thermal width. Both come from Maxwellian fits to spectra integrated over one minute.

## Times and availability

MAG `Epoch1` marks the center of each 1-second average, and the Faraday Cup records each minute at the interval center. The schema declares `time_reference="interval_center"` and `integration_seconds` of 1 or 60. Orbit positions are instantaneous (`instant`). Times and variables follow the `dscovr_h0_mag`, `dscovr_h1_fc` and `dscovr_orbit_pre` [CDAWeb master CDFs](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/).

`plan()` lists, without network access, the daily files a load reads and their state in the Store. Days without data stay in `data.missing` with a reason. `outside_coverage` marks days before 2015-06-08 for MAG and 2016-06-03 for the Faraday Cup. For the predicted orbit, the provider's listing decides.

Days the provider does not have appear as `not_in_archive`.

When comparing with lunar observations, estimate the travel time from L1 to the Moon with `orbit.moon_position` and the solar wind speed. For solar wind shifted to Earth's bow shock, see [OMNI](omni.md).
