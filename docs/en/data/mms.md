# MMS FGM and FPI

Read the magnetic field (FGM) and the fast-survey ion and electron moments (FPI) of the four
Magnetospheric Multiscale spacecraft (`mms1` to `mms4`) at the spacecraft observation times,
for studies of the magnetopause, magnetic reconnection, the bow shock and other plasma
boundaries near the Earth. Install the `[mms]` extra.

```python
import sopran as spn

view = spn.view(time=spn.period("2015-10-16T13:00", "2015-10-16T13:10"))
field = view.mms.mms1.fgm.magnetic_field.load()
ions = view.mms.mms1.fpi.ion_energy_flux.load()
electrons = view.mms.mms1.fpi.electron_density.load()
field.to_xarray().data_quality
ions.spectrogram(y="energy").show()
```

`<n>` is the spacecraft number (1 to 4) and `mms<n>` is an entry point such as `view.mms.mms1`.

| Entry point | Dimensions | Units and frame | Provider variable |
|---|---|---|---|
| `mms<n>.fgm.magnetic_field` | `time, component` | `nT`, GSE | `mms<n>_fgm_b_gse_srvy_l2` in `MMS<n>_FGM_SRVY_L2` (x, y, z) |
| `mms<n>.fgm.position` | `time, component` | `km`, GSE (from the Earth) | `mms<n>_fgm_r_gse_srvy_l2` in `MMS<n>_FGM_SRVY_L2` (x, y, z) |
| `mms<n>.fpi.ion_density` | `time` | `cm^-3` | `mms<n>_dis_numberdensity_fast` in `MMS<n>_FPI_FAST_L2_DIS-MOMS` |
| `mms<n>.fpi.ion_velocity` | `time, component` | `km/s`, GSE | `mms<n>_dis_bulkv_gse_fast` in `MMS<n>_FPI_FAST_L2_DIS-MOMS` |
| `mms<n>.fpi.ion_temperature_parallel` | `time` | `eV` | `mms<n>_dis_temppara_fast` in `MMS<n>_FPI_FAST_L2_DIS-MOMS` |
| `mms<n>.fpi.ion_temperature_perpendicular` | `time` | `eV` | `mms<n>_dis_tempperp_fast` in `MMS<n>_FPI_FAST_L2_DIS-MOMS` |
| `mms<n>.fpi.ion_energy_flux` | `time, energy_bin` | `eV/(cm^2 s sr eV)` | `mms<n>_dis_energyspectr_omni_fast` in `MMS<n>_FPI_FAST_L2_DIS-MOMS` |
| `mms<n>.fpi.electron_*` | Same | Same | `mms<n>_des_*` in `MMS<n>_FPI_FAST_L2_DES-MOMS` (the same five variables as the ions) |

SOPRAN picks the newest SPDF CDF (monthly `<YYYY>/<MM>/` folders, `_vX.Y.Z` versions) and stores
it under `raw/mms/nasa-spdf/` with the provider's layout (for example `mms1/fgm/srvy/l2/2015/10/`).
Versions are compared as numbers (`v4.10.0` is newer than `v4.9.1`). CDF fill values become NaN.

- FGM has one file per day. The field is read from the variable that keeps every record, and `mms<n>_fgm_flag_srvy_l2` is attached as the `data_quality` coordinate (`0` good; other values should not be used).
  The fourth provider component (|B|, |r|) is dropped. The rate is 8 or 16 samples per second depending on the mode.
- `fgm.position` is the 30-second definitive orbit. `spn.mms.mms1.positions()` returns positions with `origin="EARTH"` from it.
- FPI splits a day into several files (`..._<YYYYMMDD><hhmmss>_v*.cdf`, where the time in the name is the file's start).
  `load()` reads only the files that overlap the time range. To know which files exist, it reads the provider's monthly directory listing unless `download="never"`.
- FPI values carry `mms<n>_dis_errorflags_fast` (`des` for electrons) as the `data_quality` coordinate. `0` means no known problem, and each bit has its own meaning.
- The energy spectra are omnidirectional differential energy fluxes. The provider unit `keV/(cm^2 s sr keV)` has the same value as `eV/(cm^2 s sr eV)`.
  The energy table `mms<n>_dis_energy_fast` varies by record and is attached as the `(time, energy_bin)` coordinate `energy` in eV.

## Times and availability

Times are the spacecraft observation times (UTC, converted from CDF TT2000).
In the provider master CDF, FPI times mark the start of each 4.5 s sample (`time_reference="interval_start"`).
FGM times are described as interval centered but still to be confirmed (TBC), so no reference is declared.

`plan()` returns, without network access, the files a load reads, their state in the Store (`local`, `shared`, `remote`, `unavailable`) and the monthly directories.
For FPI days without local files it shows one `..._<YYYYMMDD>??????_v*.cdf` entry.
Days without data stay in the `availability` of the `load()` result with a reason: `not_downloaded`, `not_in_archive`, `outside_coverage` or `no_records`.
The first days come from the NASA SPASE dataset records (FGM 2015-09-01; FPI 2015-07-15 for mms1, 2015-06-22 for mms2, 2015-05-06 for mms3 and 2015-07-28 for mms4).
Recent observations take time to be released.

```python
plan = view.mms.mms2.fpi.electron_density.plan()
density = view.mms.mms2.fpi.electron_density.load(missing="warn")
density.missing
```

[MMS loaders in pySPEDAS](https://github.com/spedas/pyspedas/tree/master/pyspedas/projects/mms) · [MMS data at NASA SPDF](https://spdf.gsfc.nasa.gov/pub/data/mms/)
