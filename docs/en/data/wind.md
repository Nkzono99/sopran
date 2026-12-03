# Wind SWE and MFI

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

SOPRAN selects the daily SPDF CDF by version number and stores it under `raw/wind/nasa-spdf/` with the provider's directories (for example `swe/swe_k0/2009/`).
SWE density, velocity and thermal speed carry `QF_Np`, `QF_V` and `QF_Vth`, respectively, as a `data_quality` coordinate.
Flag `0` is good, and `2` and `130` indicate caution. The reader preserves these flags and maps CDF fill values to NaN.

## Times and availability

Timestamps are observation times at the spacecraft (UTC); the provider's master CDFs place them at the center of each collection interval (`time_reference="interval_center"`).
MFI values are one-minute means (`integration_seconds=60`). The SWE collection interval varies per record, so twice the provider's `Delta_time` (half the interval, in milliseconds) becomes the `integration_time` coordinate in seconds.
`Delta_time` values outside the valid range become NaN.

`plan()` lists, without network access, the daily files a load reads, their state in the Store (`local`, `shared`, `remote`, `unavailable`) and the yearly directories.
Days without data stay in the `availability` of the loaded result with a reason: `not_downloaded`, `not_in_archive`, `outside_coverage` (before 1994-11-01 for SWE, 1994-11-13 for MFI) or `no_records`.
The default `missing="empty"` returns an empty result, `"warn"` warns and `"error"` raises `DatasetNotFoundError`.

```python
plan = view.wind.mfi.magnetic_field.plan()
field = view.wind.mfi.magnetic_field.load(missing="warn")
field.missing
```

For time matching at the Earth's bow shock, see [OMNI](omni.md).

[NASA CDAWeb Wind data notes](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE quality flags](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
