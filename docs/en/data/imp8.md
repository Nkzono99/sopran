# IMP 8 MAG and MIT plasma

IMP 8 orbited Earth at about 35 Earth radii from 1973 to 2006, roughly the Moon's distance, and crossed the solar wind, the magnetosheath and the magnetotail on every orbit. Install `sopran[imp8]` to read the 15.36-second magnetic field and position and the MIT Faraday cup proton fits at the provider's times. The record overlaps the Apollo surface experiments and gives the upstream and magnetotail conditions for lunar observations of that era. [NASA CDAWeb dataset descriptions](https://cdaweb.gsfc.nasa.gov/misc/NotesI.html)

```python
import sopran as spn

view = spn.view(time=spn.period("1978-01-10T00:00", "1978-01-10T12:00"))
field = view.imp8.mag.magnetic_field.load()
density = view.imp8.plasma.proton_density.load()
region = view.imp8.plasma.region.load()
spn.stack(field.lines(components="xyz"), density.line(), region.line()).plot()
```

| Endpoint under `view.imp8` | Provider dataset | CDF variable | Dimensions | Units and frame |
|---|---|---|---|---|
| `mag.magnetic_field` | `I8_15SEC_MAG` | `B_Vector_GSE` | time, component | nT, GSE |
| `mag.magnetic_field_gsm` | `I8_15SEC_MAG` | `B_Vector_GSM` | time, component | nT, GSM |
| `mag.magnetic_field_magnitude` | `I8_15SEC_MAG` | `F1_Average_B_15s` | time | nT |
| `mag.solar_wind_flag` | `I8_15SEC_MAG` | `SW_flag` | time | 0 solar wind, 1 otherwise |
| `orbit.spacecraft_position` | `I8_15SEC_MAG` | `SC_Pos_GSE` | time, component | Earth radii, Earth-centered GSE |
| `orbit.spacecraft_position_gsm` | `I8_15SEC_MAG` | `SC_Pos_GSM` | time, component | Earth radii, Earth-centered GSM |
| `plasma.proton_density` | `I8_H0_MITPLASMA` | `proton_density_fit` | time | cm⁻³ |
| `plasma.flow_speed` | `I8_H0_MITPLASMA` | `V_fit` | time | km/s |
| `plasma.thermal_speed` | `I8_H0_MITPLASMA` | `protonV_thermal_fit` | time | km/s |
| `plasma.flow_angle_ew` | `I8_H0_MITPLASMA` | `EW_flowangle_best` | time | deg |
| `plasma.region` | `I8_H0_MITPLASMA` | `Region` | time | 1 solar wind, 2 solar wind or magnetosheath, 3 magnetosheath or magnetosphere |

The Store keeps the daily NASA SPDF CDFs (`mag/mag_15sec_cdaweb/`, `plasma_mit/mitplasma_h0/`) under `raw/imp8/nasa-spdf/`, preserving the archive's directories. [Store sharing](../guide/store-sync.md)

CDF fill values become NaN, including the fill 9 of the flags. The plasma values are the fits without region selection; the provider's `_rfilt` variants, which keep only solar wind, are not read. Select a region explicitly with `plasma.region` or `mag.solar_wind_flag`. The provider gives no flow velocity vector, only the speed and flow angles.

## Times and availability

MAG `Epoch` is the "time of last data sequence in the 15.36-second average", and the plasma files label their time only as "Time". The schema therefore declares no `time_reference`; MAG variables keep `integration_seconds=15.36`. Times and variables follow the `i8_15sec_mag` and `i8_h0_mitplasma` [CDAWeb master CDFs](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/).

`plan()` lists, without network access, the daily files a load reads and their state in the Store. Days without data stay in `data.missing` with a reason. `outside_coverage` marks days before 1973-10-30 for MAG and 1973-10-31 for the plasma data. Days the provider does not have, including gaps in tracking, appear as `not_in_archive`.

Positions are in Earth radii as the provider gives them. Convert to km before using them with `spn.Positions`.
