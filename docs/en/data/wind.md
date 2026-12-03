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

Use `plan()` to see the yearly archive directories. SOPRAN selects the daily SPDF CDF by version number and stores it under `raw/wind/nasa-spdf/`.
SWE density and velocity carry `QF_Np` and `QF_V`, respectively, as a `data_quality` coordinate.
Flag `0` is good, and `2` and `130` indicate caution. The reader preserves these flags and maps CDF fill values to NaN.

Timestamps are observation times at the spacecraft. For time matching at the Earth's bow shock, see [OMNI](omni.md).

[NASA CDAWeb Wind data notes](https://cdaweb.gsfc.nasa.gov/misc/NotesW.html) · [SWE quality flags](https://cdaweb.gsfc.nasa.gov/wind_swe_quality.html)
