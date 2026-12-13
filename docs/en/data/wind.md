# Wind SWE, MFI and 3DP

Read solar wind velocity, proton density, thermal speed and the magnetic field at Wind's observation times. Install the `[wind]` extra.

```python
import sopran as spn

view = spn.view(time=spn.period("2009-03-09T00:00", "2009-03-09T00:15"))
velocity = view.wind.swe.velocity.load()
field = view.wind.mfi.magnetic_field.load()
velocity.to_xarray().data_quality
field.plot()
```

| Entry point | Dimensions | Units and frame | Archive variable |
|---|---|---|---|
| `wind.swe.proton_density` | `time` | `cm^-3` | `WI_K0_SWE` `Np` |
| `wind.swe.velocity` | `time, component` | `km/s`, GSE | `WI_K0_SWE` `V_GSE` |
| `wind.swe.thermal_speed` | `time` | `km/s` | `WI_K0_SWE` `THERMAL_SPD` |
| `wind.mfi.magnetic_field` | `time, component` | `nT`, GSE | `WI_H0_MFI` `BGSE` (one-minute mean) |
| `wind.pm.proton_density`, `alpha_density` | `time` | `cm^-3` | `WI_PM_3DP` `P_DENS`, `A_DENS` |
| `wind.pm.proton_velocity`, `alpha_velocity` | `time, component` | `km/s`, GSE | `WI_PM_3DP` `P_VELS`, `A_VELS` |
| `wind.pm.proton_temperature`, `alpha_temperature` | `time` | `eV` | `WI_PM_3DP` `P_TEMP`, `A_TEMP` |
| `wind.elm2.spacecraft_potential` | `time` | `V` | `WI_ELM2_3DP` `SC_POT` |
| `wind.elm2.electron_density` | `time` | `cm^-3` | `WI_ELM2_3DP` `DENSITY` |
| `wind.elm2.electron_velocity` | `time, component` | `km/s`, GSE | `WI_ELM2_3DP` `VELOCITY` |
| `wind.elm2.electron_temperature` | `time` | `eV` | `WI_ELM2_3DP` `AVGTEMP` |
| `wind.elm2.electron_thermal_speed` | `time` | `km/s` | `WI_ELM2_3DP` `VTHERMAL` |

SOPRAN selects the daily SPDF CDF by version number and stores it under `raw/wind/nasa-spdf/` with the provider's directories (for example `swe/swe_k0/2009/`).
SWE density, velocity and thermal speed carry `QF_Np`, `QF_V` and `QF_Vth`, respectively, as a `data_quality` coordinate.
Flag `0` is good, and `2` and `130` indicate caution. The reader preserves these flags and maps CDF fill values to NaN.

## 3DP ion and electron moments and spacecraft potential

`pm` holds the proton and alpha moments that PESA Low computes on board at spin resolution (about 3 s; `WI_PM_3DP`, `3dp/3dp_pm/`).
`elm2` holds the EESA Low electron moments and the spacecraft potential estimated from electrons alone (`WI_ELM2_3DP`, `3dp/3dp_elm2/`).
Temperatures stay in the provider's eV, and the spacecraft potential, given in eV per unit charge, is treated as volts.
Both carry `VALID` as the `data_quality` coordinate. **For 3DP, `1` is good and `0` is bad**, the opposite of the SWE flags.

The PM master CDF notes that proton and alpha densities are fill values from 2009-05-19 to 2010-05-11 and noisy from 2012-03-08 to 2012-05-15.
SOPRAN does not hold a coverage start for 3DP; days missing from the provider's listing appear as `not_in_archive`.

## Times and availability

Timestamps are observation times at the spacecraft (UTC); the provider's master CDFs place them at the center of each collection interval (`time_reference="interval_center"`).
MFI values are one-minute means (`integration_seconds=60`). The SWE collection interval varies per record, so twice the provider's `Delta_time` (half the interval, in milliseconds) becomes the `integration_time` coordinate in seconds.
`Delta_time` values outside the valid range become NaN.

`plan()` lists, without network access, the daily files a load reads, their state in the Store (`local`, `shared`, `remote`, `unavailable`) and the yearly directories.
Days without data stay in the `availability` of the loaded result with a reason: `not_downloaded`, `not_in_archive`, `outside_coverage` (before 1994-11-01 for SWE, 1994-11-13 for MFI; not applied to 3DP) or `no_records`.
The default `missing="empty"` returns an empty result, `"warn"` warns and `"error"` raises `DatasetNotFoundError`.

```python
plan = view.wind.mfi.magnetic_field.plan()
field = view.wind.mfi.magnetic_field.load(missing="warn")
field.missing
```

For time matching at the Earth's bow shock, see [OMNI](omni.md).

[NASA CDAWeb Wind data notes](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE quality flags](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
