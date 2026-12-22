# Data Overview

This page lists the data sources SOPRAN supports and what is implemented for each.
Each data page describes variable dimensions, units, and frames, where the data comes from, how calibration and quality are handled, and known limitations.

## Support

| Source | Entry point | Auto retrieval | Loading | Calibration and derived products | Cache | Pipeline |
|---|---|---|---|---|---|---|
| [KAGUYA PACE](kaguya/pace.md) | `spn.kaguya.esa1` etc. | Yes, DARTS | Yes | Energy flux, pitch-angle spectra | Yes | Yes |
| [KAGUYA LMAG and orbit](kaguya/lmag-orbit.md) | `spn.kaguya.lmag`, `spn.kaguya.orbit` | Yes, DARTS | Yes | Orbit geometry, solar zenith angle, field-line connection | Yes | — |
| [KAGUYA LRS](kaguya/lrs.md) | `spn.kaguya.lrs` | Yes, DARTS | Yes | Electric field level, power spectral density | Yes | — |
| [ARTEMIS](artemis.md) | `spn.artemis` | ○ SPDF | ○ | — | Source files only | — |
| [THEMIS](themis.md) | `spn.themis` | ○ SPDF | ○ | — | Source files only | — |
| [MMS](mms.md) | `spn.mms` | SPDF | Yes | FGM field, FPI ion and electron moments (four spacecraft) | Source files only | — |
| [Lunar Prospector](lunar-prospector.md) | `spn.lunar_prospector` | ○ PDS PPI | ○ | — | Source files only | — |
| [Blue Ghost 1 LMS](blue-ghost.md) | `spn.blue_ghost.lms` | ○ PDS PPI | ○ | Archive-calibrated magnetic and electric fields | Source files only | — |
| [Chandrayaan-1 SARA and M³](chandrayaan1.md) | `spn.chandrayaan1` | ESA PSA and NASA PDS | Yes | EDR counts, reflectance | Source files only | — |
| [Wind](wind.md) | `spn.wind` | SPDF | Yes | SWE solar wind, MFI field, 3DP ion and electron moments, spacecraft potential | Source files only | — |
| [Parker Solar Probe](psp.md) | `spn.psp` | SPDF | Yes | FIELDS field, SWEAP (SPC and SPAN-i) ions | Source files only | — |
| [Solar Orbiter](solar-orbiter.md) | `spn.solar_orbiter` | SPDF | Yes | MAG field (RTN), SWA-PAS proton moments | Source files only | — |
| [MAVEN](maven.md) | `spn.maven` | SPDF | Yes | MAG field, SWIA ions, SWEA electrons | Source files only | — |
| [ACE](ace.md) | `spn.ace` | SPDF | Yes | MAG field and SWEPAM plasma | Source files only | — |
| [DSCOVR](dscovr.md) | `spn.dscovr` | SPDF | Yes | MAG field, Faraday Cup solar wind, Moon position | Source files only | — |
| [Geotail](geotail.md) | `spn.geotail` | SPDF | Yes | MGF field, CPI solar wind and magnetospheric plasma | Source files only | — |
| [Explorer 35](explorer35.md) | `spn.explorer35` | SPDF | Yes | Lunar-orbit field (GSE), solar wind plasma, Moon-centered positions (1967–1972) | Source files only | — |
| [IMP 8](imp8.md) | `spn.imp8` | SPDF | Yes | MAG field and position, MIT plasma proton fits | Source files only | — |
| [LADEE, Apollo and IM-1](lunar-observations.md) | `spn.ladee`, `spn.apollo`, `spn.im1` | NASA PDS | Yes | Calibrated tables and spectra | Source files only | — |
| [Chandrayaan-3 RAMBHA-LP](lunar-observations.md) | `spn.chandrayaan3.rambha_lp` | Manual from PRADAN | PDS4 tables | Archive values | — | — |
| [OMNI](omni.md) | `spn.omni` | Yes, SPDF | Yes | Matching to observation times | Source files only | — |
| [Moon maps](moon/index.md) | `spn.moon` | DEM and Diviner | Yes | Solar zenith angle, illumination, shadow | — | — |
| [High-resolution DEM tiles](moon/tiles.md) | `spn.moon.dem` (tiled product via `source=`) | Yes, DARTS and imbrium | Yes | Region crop and mosaic | — | — |
| [Magnetic anomaly catalog](moon/magnetic-anomalies.md) | `spn.moon.magnetic_anomalies()` | Not needed (bundled) | Yes | — | — | — |

"Auto retrieval" means that with `download="missing"` (the default) missing source files are retrieved into the Store's `raw/`.
"Cache" means computed results can be kept in the Store with `cache="use"` ([Storing Data](../guide/store.md)).

Research prototypes (electron reflectometry, wave-candidate extraction) are kept apart from the regular entry points in [Experimental](../experimental/index.md).

## Common arguments

Time-series endpoints share these arguments.

| Argument | Values | Meaning |
|---|---|---|
| `time` | `TimeRange` | Time range; can be omitted when called through a `View` or `Case` |
| `download` | `"missing"`, `"never"`, `"always"` | Source file retrieval policy ([Configuration](../guide/configuration.md#download-policy)) |
| `missing` | `"empty"`, `"warn"`, `"error"` | When source files are missing: return an empty result, warn and return, or raise |
| `cache` | `"use"`, `"refresh"`, `"never"` | Reuse of computed results (derived products only) |

KAGUYA endpoints take `missing`, with default `"empty"`. Missing source files therefore do not raise;
when processing long periods, set `missing="warn"` or `"error"` so gaps are not overlooked.

## Missing values and zeros

SOPRAN keeps not-retrieved, not-observed, fill values, and observed zeros distinct.
Fill values are converted to NaN according to each data specification (PACE `65535`, LRS CDF pad values, OMNI per-variable fill values, …),
while observed zero counts stay zero. The rules per data source are on each page.
