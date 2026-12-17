# Parker Solar Probe FIELDS and SWEAP

Read the Parker Solar Probe (PSP) magnetic field (FIELDS MAG) and solar wind ions (SWEAP SPC
and SPAN-i) at the spacecraft observation times, for studies of the near-Sun solar wind, its
structure and its turbulence. Install the `[psp]` extra.

```python
import sopran as spn

view = spn.view(time=spn.period("2021-04-29T00:00", "2021-04-29T06:00"))
field = view.psp.fields.magnetic_field.load()
velocity = view.psp.spc.proton_velocity.load()
ions = view.psp.spi.ion_energy_flux.load()
velocity.to_xarray().data_quality
ions.spectrogram(y="energy").show()
```

| Entry point | Dimensions | Units and frame | Provider variable |
|---|---|---|---|
| `psp.fields.magnetic_field` | `time, component` | `nT`, RTN | `psp_fld_l2_mag_RTN_1min` in `PSP_FLD_L2_MAG_RTN_1MIN` (1-min samples) |
| `psp.spc.proton_density` | `time` | `cm^-3` | `np_fit` in `PSP_SWP_SPC_L3I` |
| `psp.spc.proton_velocity` | `time, component` | `km/s`, RTN (inertial) | `vp_fit_RTN` in `PSP_SWP_SPC_L3I` |
| `psp.spc.proton_thermal_speed` | `time` | `km/s` | `wp_fit` in `PSP_SWP_SPC_L3I` |
| `psp.spc.position` | `time, component` | `km`, HCI (from the Sun) | `sc_pos_HCI` in `PSP_SWP_SPC_L3I` |
| `psp.spi.ion_density` | `time` | `cm^-3` | `DENS` in `PSP_SWP_SPI_SF00_L3_MOM` |
| `psp.spi.ion_velocity` | `time, component` | `km/s`, RTN | `VEL_RTN_SUN` in `PSP_SWP_SPI_SF00_L3_MOM` |
| `psp.spi.ion_temperature` | `time` | `eV` | `TEMP` in `PSP_SWP_SPI_SF00_L3_MOM` |
| `psp.spi.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `EFLUX_VS_ENERGY` in `PSP_SWP_SPI_SF00_L3_MOM` |

SOPRAN picks the newest daily SPDF CDF (yearly `<YYYY>/` folders, `_vNN` version) and stores it
under `raw/psp/nasa-spdf/` with the provider's layout (for example `sweap/spc/l3/l3i/2021/`).
CDF fill values become NaN.

- SPC values come from one-dimensional Maxwellian fits and include all qualities (the variables without `_gd`). `general_flag` is attached as the `data_quality` coordinate (`0` good, positive bad, `-1` not determined).
  The master CDF gives no unit for `vp_fit_RTN`; it is labelled `km/s` following the provider description. `wp_fit` is the radial most probable thermal speed.
- `spn.psp.positions()` returns positions with `origin="SUN"` from `sc_pos_HCI` in the SPC files.
- SPAN-i values are partial moments. Part of the distribution lies outside the field of view, so the density and other moments can be underestimates.
  The velocity is in RTN in the Sun's rest frame, with the spacecraft velocity removed. The bitwise `QUALITY_FLAG` is attached as the `data_quality` coordinate.
- The SPAN-i energy table `ENERGY_VALS` varies by record. It is attached as the `(time, energy_bin)` coordinate `energy` in eV.
- MAG quality flags are on a separate time axis, so they are not attached.

## Times and availability

Times are the spacecraft observation times (UTC, converted from CDF TT2000).
In the provider master CDF, SPAN-i times mark the center of each sample (`time_reference="interval_center"`).
The MAG and SPC master CDFs do not say where their times lie in the sample, so no reference is declared.
SPAN-i accumulation times depend on the instrument mode, so no fixed `integration_seconds` is declared.

`plan()` returns, without network access, the daily files a load reads, their state in the Store (`local`, `shared`, `remote`, `unavailable`) and the yearly directories.
Days without data stay in the `availability` of the `load()` result with a reason: `not_downloaded`, `not_in_archive`, `outside_coverage` (before 2018-10-06 for MAG and SPC and 2018-10-02 for SPAN-i) or `no_records`.
The first days come from the NASA SPASE dataset records. Recent observations take several months to be released.

```python
plan = view.psp.spi.ion_density.plan()
density = view.psp.spi.ion_density.load(missing="warn")
density.missing
```

[PSP loaders in pySPEDAS](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/psp) · [PSP data at NASA SPDF](https://spdf.gsfc.nasa.gov/pub/data/psp/)
