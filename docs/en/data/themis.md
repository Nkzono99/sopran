# THEMIS

THEMIS is the NASA mission that launched five probes on 17 February 2007 to study Earth's magnetosphere and substorms.
Probes A, D and E (THEMIS-A, THEMIS-D, THEMIS-E) still orbit the Earth and are read in SOPRAN with `spn.themis`.
B and C moved to lunar orbit as ARTEMIS P1 and P2 and are read with [ARTEMIS](artemis.md) (`spn.artemis`).
SOPRAN reads the FGM magnetic field, ESA energy fluxes, moments and quality flags, and the Earth-centred spacecraft position from NASA SPDF CDF files.
Reading needs `cdflib` and `xarray` (`[themis]`).

## Variables

| Entry point (same for `d` and `e`) | Dimensions | Units | Contents |
|---|---|---|---|
| `th.a.fgm.magnetic_field` | `time, component` | nT | Spin-resolution (~3 s) field vector (FGS, GSE). Alias `b` |
| `th.a.fgm.magnetic_field_gsm` | `time, component` | nT | The same field in GSM. Alias `b_gsm` |
| `th.a.esa.ion_energy_flux` | `time, energy_bin` | eV/(cm^2 s sr eV) | Ion differential energy flux |
| `th.a.esa.electron_energy_flux` | `time, energy_bin` | eV/(cm^2 s sr eV) | Electron differential energy flux |
| `th.a.esa.ion_density` | `time` | cm^-3 | Ion density (ground-processed moment) |
| `th.a.esa.ion_velocity` | `time, component` | km/s | Ion velocity (GSE) |
| `th.a.esa.electron_density` | `time` | cm^-3 | Electron density |
| `th.a.esa.ion_data_quality`, `electron_data_quality` | `time` | 1 | ESA moment quality flags for the selected mode |
| `th.a.state.position` | `time, component` | km | Spacecraft position in Earth-centred GSE. Alias `pos` |
| `th.a.state.position_gsm` | `time, component` | km | Spacecraft position in Earth-centred GSM. Alias `pos_gsm` |

The CDF variable names, units and time conventions follow the same THEMIS product specification as ARTEMIS (`tha_fgs_gse`, `tha_peir_density`, `tha_pos_gse`, and so on).
The energies of the energy fluxes are the per-record coordinate `energy` (`time, energy_bin`, eV), kept in their native bins.

```python
th = spn.themis
time = spn.period("2008-02-26T03:00", "2008-02-26T06:00")

th.a.fgm.magnetic_field.plan(time)            # dataset ID and source directories
b = th.a.fgm.magnetic_field_gsm.load(time)
flux = th.a.esa.ion_energy_flux.load(time)
pos = th.a.positions(time)                    # Earth-centred GSE Positions

spn.stack(
    th.a.esa.ion_energy_flux.spectrogram(time),
    th.a.esa.electron_energy_flux.spectrogram(time),
    th.a.fgm.magnetic_field_gsm.lines(time, components="xyz"),
).plot()
```

ESA modes (`mode="reduced"`, `"full"`, `"burst"`) and quality flags work as for [ARTEMIS](artemis.md).

## Retrieval and file layout

Source files are daily files named like `tha_l2_fgm_YYYYMMDD_vNN.cdf` under
`https://spdf.gsfc.nasa.gov/pub/data/themis/<tha|thd|the>/l2/<fgm|esa>/YYYY/`, and positions come from Level 1 CDF files under `l1/state/YYYY/`.
SOPRAN picks the newest version for the day from the yearly directory listing, stores it under the Store's
`raw/themis/nasa-spdf/themis/<tha|thd|the>/...` and records its source and checksum. `download` and `missing` work as for ARTEMIS.

Days before the launch (2007-02-17) count as `outside_coverage`.
Later days with no file in the archive (before an instrument was switched on, or during a pause in operations) become `not_in_archive` after the listing is read.

## Interpretation notes

- The field is the all-quality spin-resolution value (FGS). The higher-rate `fgl` and `fgh` and the quality-filtered `*Q` variables are not read.
- Field and position are returned in GSE and GSM as archived; SOPRAN does not transform them.
- ESA moments are the archive's ground-processed values. The mode-specific `*_data_quality` flags are kept: `0` indicates good records and `NaN` a missing flag.
- The state files give no units attribute on `*_pos_gse` and `*_pos_gsm`. The matching orbit-plot variables in the same files (`*_pos_gseV` and so on) are in km, so SOPRAN treats them as km.

Source: [NASA SPDF THEMIS](https://spdf.gsfc.nasa.gov/pub/data/themis/)
