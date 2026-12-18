# MAVEN MAG, SWIA and SWEA

Read the MAVEN magnetic field, ions and electrons at the spacecraft observation times, for
studies of the interaction of the solar wind with the induced magnetosphere and ionosphere of
Mars. Install the `[maven]` extra.

```python
import sopran as spn

view = spn.view(time=spn.period("2015-03-08T00:00", "2015-03-08T06:00"))
field = view.maven.mag.magnetic_field.load()
density = view.maven.swia.ion_density.load()
electrons = view.maven.swea.electron_energy_flux.load()
density.to_xarray().data_quality
electrons.spectrogram(y="energy").show()
```

| Entry point | Dimensions | Units and frame | Provider variable |
|---|---|---|---|
| `maven.mag.magnetic_field` | `time, component` | `nT`, MSO | `OB_B` in `MVN_MAG_L2-SUNSTATE-1SEC` (1-s samples) |
| `maven.mag.position` | `time, component` | `km`, MSO (from Mars) | `POSN` in `MVN_MAG_L2-SUNSTATE-1SEC` |
| `maven.swia.ion_density` | `time` | `cm^-3` | `density` in `MVN_SWI_L2_ONBOARDSVYMOM` |
| `maven.swia.ion_velocity` | `time, component` | `km/s`, MSO | `velocity_mso` in `MVN_SWI_L2_ONBOARDSVYMOM` |
| `maven.swia.ion_temperature` | `time, component` | `eV`, MSO axes | `temperature_mso` in `MVN_SWI_L2_ONBOARDSVYMOM` |
| `maven.swia.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `spectra_diff_en_fluxes` in `MVN_SWI_L2_ONBOARDSVYSPEC` |
| `maven.swea.electron_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `diff_en_fluxes` in `MVN_SWE_L2_SVYSPEC` |

SOPRAN picks the newest daily SPDF CDF (monthly `<YYYY>/<MM>/` folders, `_vNN_rNN` version and
revision) and stores it under `raw/maven/nasa-spdf/` with the provider's layout (for example
`swea/l2/svyspec/2015/03/`). CDF fill values become NaN.

- The MAG field and position are in the provider's Sun-State (SS) coordinates. For MAVEN MAG these are MSO coordinates (X from Mars to the Sun, Z north of the orbital plane of Mars), so they carry `frame="MSO"`.
  `spn.maven.positions()` returns positions with `origin="MARS"`.
- SWIA moments are computed on board, and the density assumes all ions are protons. `quality_flag` is attached as the `data_quality` coordinate (`1` good, `0` bad).
- SWEA spectra carry `quality` as the `data_quality` coordinate (`2` good, `1` unknown, `0` low-energy anomaly). The provider notes that it is not assessed before 2014-11-15.
- The spectrum energy tables (`energy_spectra`, `energy`) are fixed across records. As for other instruments, they are attached to every record as the `(time, energy_bin)` coordinate `energy` in eV.

## Times and availability

Times are the spacecraft observation times (UTC, converted from CDF TT2000).
In the provider master CDFs, SWIA times mark the start of each sample (`time_reference="interval_start"`) and SWEA times the center (`"interval_center"`).
The MAG master CDF does not say where its times lie in the sample, so no reference is declared.
SWIA and SWEA accumulation times depend on the telemetry mode, so no fixed `integration_seconds` is declared.

`plan()` returns, without network access, the daily files a load reads, their state in the Store (`local`, `shared`, `remote`, `unavailable`) and the monthly directories.
Days without data stay in the `availability` of the `load()` result with a reason: `not_downloaded`, `not_in_archive`, `outside_coverage` (before 2014-10-10 for MAG and 2014-03-19 for SWIA and SWEA) or `no_records`.
The first days come from the NASA SPASE dataset records. The MAG files on SPDF end on 2019-02-15.

```python
plan = view.maven.swia.ion_velocity.plan()
velocity = view.maven.swia.ion_velocity.load(missing="warn")
velocity.missing
```

[MAVEN loaders in pySPEDAS](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/maven) · [MAVEN data at NASA SPDF](https://spdf.gsfc.nasa.gov/pub/data/maven/)
