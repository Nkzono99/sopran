# Schemas

This page is generated from the SOPRAN schema definitions (`InstrumentSchema`).
Do not edit it by hand: change the schema in code, then regenerate it with
`python -m sopran.schema_docs --language en docs/en/reference/schemas.md`.
The columns are the variable name, dimensions, units, data type, frame, time
(time scale, time reference and integration time), quality-flag coordinate,
aliases, and description.

## kaguya / esa1

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| energy_flux | time, energy, look | eV/(cm^2 s sr eV) |  |  |  |  | eflux, differential_energy_flux | KAGUYA PACE ESA1 differential electron energy flux derived from counts with PACE INFO calibration tables. |
| counts | time, energy, look | count |  |  |  |  |  | Raw ESA1 counts. |
| energy | energy | channel |  |  |  |  |  | PACE ESA1 energy channel index by default; calibrated loads replace it with PACE INFO energy centers in eV. |
| quality | time | flag |  |  |  |  | q, quality_flag | Quality flag. |

## kaguya / esa2

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| energy_flux | time, energy, look | eV/(cm^2 s sr eV) |  |  |  |  | eflux, differential_energy_flux | KAGUYA PACE ESA2 differential electron energy flux derived from counts with PACE INFO calibration tables. |
| counts | time, energy, look | count |  |  |  |  |  | Raw ESA2 counts. |
| energy | energy | channel |  |  |  |  |  | PACE ESA2 energy channel index by default; calibrated loads replace it with PACE INFO energy centers in eV. |
| quality | time | flag |  |  |  |  | q, quality_flag | Quality flag. |

## kaguya / ima

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| energy_flux | time, energy, look | eV/(cm^2 s sr eV) |  |  |  |  | eflux, differential_energy_flux | KAGUYA PACE IMA differential ion energy flux derived from counts with PACE INFO calibration tables. |
| counts | time, energy, look | count |  |  |  |  |  | Raw IMA counts. |
| energy | energy | channel |  |  |  |  |  | PACE IMA energy channel index by default; calibrated loads replace it with PACE INFO energy centers in eV. |
| quality | time | flag |  |  |  |  | q, quality_flag | Quality flag. |

## kaguya / iea

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| energy_flux | time, energy, look | eV/(cm^2 s sr eV) |  |  |  |  | eflux, differential_energy_flux | KAGUYA PACE IEA differential ion energy flux derived from counts with PACE INFO calibration tables. |
| counts | time, energy, look | count |  |  |  |  |  | Raw IEA counts. |
| energy | energy | channel |  |  |  |  |  | PACE IEA energy channel index by default; calibrated loads replace it with PACE INFO energy centers in eV. |
| quality | time | flag |  |  |  |  | q, quality_flag | Quality flag. |

## kaguya / lmag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | MOON_ME |  |  | b, lmag, bme, b_moon_me | KAGUYA LMAG magnetic field vector in the Moon Mean Earth frame. |
| magnetic_field_gse | time, component | nT |  | GSE |  |  | bgse, b_gse | KAGUYA LMAG magnetic field vector in the GSE frame. |
| magnetic_field_magnitude | time | nT |  |  |  |  | bmag, magnetic_field_strength | Magnitude of the KAGUYA LMAG magnetic field vector. |

## kaguya / lrs

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| npw_rx1 | time, frequency | dB |  |  |  |  | kgy_lrs_npw_rx1 | KAGUYA LRS NPW receiver 1 spectrum. |
| npw_rx2 | time, frequency | dB |  |  |  |  | kgy_lrs_npw_rx2 | KAGUYA LRS NPW receiver 2 spectrum. |
| npw_mode | time | flag |  |  |  |  | kgy_lrs_npw_mode | KAGUYA LRS NPW mode flag. |
| wfc_ex_db | time, frequency | dB |  |  |  |  | kgy_lrs_wfc_ex_db, kgy_lrs_wfc_Ex, kgy_lrs_wfc_Ex_dB | KAGUYA LRS WFC Ex raw electric-field spectrum in dB. |
| wfc_ey_db | time, frequency | dB |  |  |  |  | kgy_lrs_wfc_ey_db, kgy_lrs_wfc_Ey, kgy_lrs_wfc_Ey_dB | KAGUYA LRS WFC Ey raw electric-field spectrum in dB. |
| wfc_gain | time | dB |  |  |  |  | kgy_lrs_wfc_gain | KAGUYA LRS WFC gain decoded from the Gain flag. |
| wfc_mode | time | flag |  |  |  |  | kgy_lrs_wfc_mode | Raw KAGUYA LRS WFC Mode support byte. |
| wfc_ex_field | time, frequency | dB uV/m |  |  |  |  | wfc_ex_physical, kgy_lrs_wfc_ex_phys, kgy_lrs_wfc_Ex_phys | KAGUYA LRS WFC Ex field level after gain and band correction. |
| wfc_ey_field | time, frequency | dB uV/m |  |  |  |  | wfc_ey_physical, kgy_lrs_wfc_ey_phys, kgy_lrs_wfc_Ey_phys | KAGUYA LRS WFC Ey field level after gain and band correction. |
| wfc_ex_power_spectral_density | time, frequency | (V/m)^2/Hz |  |  |  |  | wfc_ex_power, kgy_lrs_wfc_ex_phys2, kgy_lrs_wfc_Ex_phys2 | KAGUYA LRS WFC Ex electric-field power spectral density. |
| wfc_ey_power_spectral_density | time, frequency | (V/m)^2/Hz |  |  |  |  | wfc_ey_power, kgy_lrs_wfc_ey_phys2, kgy_lrs_wfc_Ey_phys2 | KAGUYA LRS WFC Ey electric-field power spectral density. |
| wfc_xymode | time | flag |  |  |  |  | kgy_lrs_wfc_xymode | KAGUYA LRS WFC XY mode decoded from the Mode flag. |
| wfc_fband | time | flag |  |  |  |  | kgy_lrs_wfc_fband | KAGUYA LRS WFC frequency band decoded from the Mode flag. |
| wfc_omode | time | flag |  |  |  |  | kgy_lrs_wfc_omode | KAGUYA LRS WFC operation mode decoded from the Mode flag. |
| wfc_pdc_ti | time | count |  |  |  |  | kgy_lrs_wfc_pdc_ti, kgy_lrs_wfc_pdc-ti | KAGUYA LRS WFC PDC-TI 48-bit spacecraft observation-time counter; this is not UTC. |
| wfc_pdc_ti_words | time, pdc_word | counter word |  |  |  |  |  | Raw high, middle, and low uint16 words of the KAGUYA LRS WFC PDC-TI counter. |
| wfc_postgap | time | flag |  |  |  |  | kgy_lrs_wfc_postgap | KAGUYA LRS WFC PostGap flag. |

## kaguya / orbit

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| position | time, component | km |  | MOON_ME |  |  | rme, r_moon_me | KAGUYA spacecraft position vector in the Moon Mean Earth frame. |
| position_gse | time, component | km |  | GSE |  |  | rgse, r_gse | KAGUYA spacecraft position vector in the GSE frame. |
| radial_distance | time | km |  | MOON_ME |  |  | radius, r | Distance from the Moon center to the KAGUYA spacecraft. |
| altitude | time | km |  | MOON_ME |  |  |  | KAGUYA altitude above a spherical Moon reference radius. |
| subpoint | time, component | deg |  | MOON_ME |  |  |  | Spherical Moon subpoint longitude and latitude. |
| sza | time | deg |  | MOON_ME |  |  |  | Solar zenith angle at the spherical Moon subpoint, computed from SPICE Sun geometry unless an explicit Sun direction vector is supplied. |

## kaguya / lmag / magnetic_connection

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| connected_any | time | flag | bool |  |  |  |  | Whether either magnetic-field direction intersects the sphere. |
| connected_plus | time | flag | bool |  |  |  |  | Whether the plus magnetic-field direction intersects the sphere. |
| connected_minus | time | flag | bool |  |  |  |  | Whether the minus magnetic-field direction intersects the sphere. |
| footpoint_plus_lon | time | deg |  | MOON_ME |  |  |  | Plus-direction spherical footpoint longitude. |
| footpoint_plus_lat | time | deg |  | MOON_ME |  |  |  | Plus-direction spherical footpoint latitude. |
| footpoint_minus_lon | time | deg |  | MOON_ME |  |  |  | Minus-direction spherical footpoint longitude. |
| footpoint_minus_lat | time | deg |  | MOON_ME |  |  |  | Minus-direction spherical footpoint latitude. |
| distance_plus_km | time | km |  |  |  |  |  | Distance along the plus magnetic-field direction to the sphere. |
| distance_minus_km | time | km |  |  |  |  |  | Distance along the minus magnetic-field direction to the sphere. |
| incidence_angle_plus_deg | time | deg |  |  |  |  |  | Acute angle between plus field line and local surface normal. |
| incidence_angle_minus_deg | time | deg |  |  |  |  |  | Acute angle between minus field line and local surface normal. |
| altitude_km | time | km |  |  |  |  |  | Spacecraft altitude above the spherical reference radius. |

## artemis / fgm

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, 3 s |  | b, fgm | FGM spin-resolution (~3 s, FGS) magnetic field vector in GSE. |

## artemis / esa

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center |  | ion_eflux, esa | ESA ion differential energy flux; the energy table is the per-record (time, energy_bin) coordinate 'energy' in eV. |
| electron_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center |  | electron_eflux | ESA electron differential energy flux; the energy table is the per-record (time, energy_bin) coordinate 'energy' in eV. |
| ion_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | ESA ground-processed ion density moment. |
| ion_velocity | time, component | km/s |  | GSE | UTC, interval_center | data_quality | ion_bulk_velocity | ESA ground-processed ion bulk velocity moment in GSE. |
| electron_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | ESA ground-processed electron density moment. |
| ion_data_quality | time | 1 |  |  | UTC, interval_center |  |  | Native ESA ion moment quality flags (0 is good; missing flags are NaN). |
| electron_data_quality | time | 1 |  |  | UTC, interval_center |  |  | Native ESA electron moment quality flags (0 is good; missing flags are NaN). |

## artemis / state

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| position | time, component | km |  | SSE | UTC, instant |  |  | THEMIS state position relative to the Moon centre in SSE coordinates. |

## themis / fgm

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, 3 s |  | b, fgm | FGM spin-resolution (~3 s, FGS) magnetic field vector in GSE (all qualities). |
| magnetic_field_gsm | time, component | nT |  | GSM | UTC, 3 s |  | b_gsm | FGM spin-resolution (~3 s, FGS) magnetic field vector in GSM (all qualities). |

## themis / esa

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center |  | ion_eflux, esa | ESA ion differential energy flux; the energy table is the per-record (time, energy_bin) coordinate 'energy' in eV. |
| electron_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center |  | electron_eflux | ESA electron differential energy flux; the energy table is the per-record (time, energy_bin) coordinate 'energy' in eV. |
| ion_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | ESA ground-processed ion density moment. |
| ion_velocity | time, component | km/s |  | GSE | UTC, interval_center | data_quality | ion_bulk_velocity | ESA ground-processed ion bulk velocity moment in GSE. |
| electron_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | ESA ground-processed electron density moment. |
| ion_data_quality | time | 1 |  |  | UTC, interval_center |  |  | Native ESA ion moment quality flags (0 is good; missing flags are NaN). |
| electron_data_quality | time | 1 |  |  | UTC, interval_center |  |  | Native ESA electron moment quality flags (0 is good; missing flags are NaN). |

## themis / state

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| position | time, component | km |  | GSE | UTC, instant |  | pos | THEMIS state position relative to the Earth centre in GSE coordinates. |
| position_gsm | time, component | km |  | GSM | UTC, instant |  | pos_gsm | THEMIS state position relative to the Earth centre in GSM coordinates. |

## mms / fgm

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC | data_quality |  | FGM survey magnetic field (8 or 16 samples/s) in GSE; all records, with the FGM quality flag. |
| position | time, component | km |  | GSE | UTC |  |  | Definitive spacecraft position from the Earth in GSE, 30-second cadence. |

## mms / fpi

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC, interval_start | data_quality |  | FPI fast-survey ion (DIS) number density. |
| ion_velocity | time, component | km/s |  | GSE | UTC, interval_start | data_quality |  | FPI fast-survey ion (DIS) bulk velocity in GSE. |
| ion_temperature_parallel | time | eV |  |  | UTC, interval_start | data_quality |  | FPI fast-survey ion (DIS) temperature parallel to B. |
| ion_temperature_perpendicular | time | eV |  |  | UTC, interval_start | data_quality |  | FPI fast-survey ion (DIS) temperature perpendicular to B. |
| ion_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_start | data_quality |  | FPI fast-survey ion (DIS) omnidirectional differential energy flux versus energy; the energy table is the (time, energy_bin) coordinate 'energy' in eV. |
| electron_density | time | cm^-3 |  |  | UTC, interval_start | data_quality |  | FPI fast-survey electron (DES) number density. |
| electron_velocity | time, component | km/s |  | GSE | UTC, interval_start | data_quality |  | FPI fast-survey electron (DES) bulk velocity in GSE. |
| electron_temperature_parallel | time | eV |  |  | UTC, interval_start | data_quality |  | FPI fast-survey electron (DES) temperature parallel to B. |
| electron_temperature_perpendicular | time | eV |  |  | UTC, interval_start | data_quality |  | FPI fast-survey electron (DES) temperature perpendicular to B. |
| electron_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_start | data_quality |  | FPI fast-survey electron (DES) omnidirectional differential energy flux versus energy; the energy table is the (time, energy_bin) coordinate 'energy' in eV. |

## wind / mfi

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, interval_center, 60 s |  |  | MFI one-minute mean magnetic field. |

## wind / swe

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | SWE proton density. |
| velocity | time, component | km/s |  | GSE | UTC, interval_center | data_quality |  | SWE solar wind velocity. |
| thermal_speed | time | km/s |  |  | UTC, interval_center | data_quality |  | SWE most probable proton thermal speed. |

## psp / fields

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | RTN | UTC |  |  | FIELDS fluxgate magnetic field, 1-minute cadence, in RTN coordinates. |

## psp / spc

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC | data_quality |  | SPC proton density from Maxwellian fits (all qualities). |
| proton_velocity | time, component | km/s |  | RTN | UTC | data_quality |  | SPC proton bulk velocity from Maxwellian fits in the inertial RTN frame. |
| proton_thermal_speed | time | km/s |  |  | UTC | data_quality |  | SPC proton radial most probable thermal speed from Maxwellian fits. |
| position | time, component | km |  | HCI | UTC |  |  | Spacecraft position from the Sun in heliocentric inertial (HCI) coordinates. |

## psp / spi

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC, interval_center | data_quality |  | SPAN-i partial-moment proton density (part of the distribution is outside the field of view). |
| ion_velocity | time, component | km/s |  | RTN | UTC, interval_center | data_quality |  | SPAN-i partial-moment proton velocity in RTN, spacecraft velocity removed. |
| ion_temperature | time | eV |  |  | UTC, interval_center | data_quality |  | SPAN-i partial-moment temperature (mean of the tensor trace). |
| ion_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center | data_quality |  | SPAN-i differential energy flux versus energy; the energy table is the (time, energy_bin) coordinate 'energy' in eV. |

## solar_orbiter / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | RTN | UTC, 60 s | data_quality |  | MAG 1-minute magnetic field vector. |

## solar_orbiter / swa

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC, interval_center |  |  | PAS ground-computed proton density. |
| velocity | time, component | km/s |  | RTN | UTC, interval_center |  |  | PAS ground-computed proton bulk velocity. |
| temperature | time | eV |  |  | UTC, interval_center |  |  | PAS ground-computed proton temperature. |
| temperature_rtn | time, component | eV |  | RTN | UTC, interval_center |  |  | Diagonal proton temperature components in RTN (Tr, Tt, Tn). |
| spacecraft_velocity | time, component | km/s |  | RTN | UTC, interval_center |  |  | Solar Orbiter velocity in RTN, as delivered with the moments. |

## maven / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | MSO | UTC |  |  | MAG outboard magnetic field, 1-s samples in Sun-State (MSO) coordinates. |
| position | time, component | km |  | MSO | UTC |  |  | Spacecraft position from Mars in Sun-State (MSO) coordinates (MAG files). |

## maven / swia

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC, interval_start | data_quality |  | SWIA onboard ion density, computed assuming all ions are protons. |
| ion_velocity | time, component | km/s |  | MSO | UTC, interval_start | data_quality |  | SWIA onboard ion bulk velocity. |
| ion_temperature | time, component | eV |  | MSO | UTC, interval_start | data_quality |  | SWIA onboard ion temperature along the MSO axes. |
| ion_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_start |  |  | SWIA onboard survey ion differential energy flux; the energy table is the (time, energy_bin) coordinate 'energy' in eV. |

## maven / swea

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| electron_energy_flux | time, energy_bin | eV/(cm^2 s sr eV) |  |  | UTC, interval_center | data_quality |  | SWEA survey electron differential energy flux; the energy table is the (time, energy_bin) coordinate 'energy' in eV. |

## explorer35 / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, interval_start, 81.92 s | data_quality |  | GSFC magnetometer 81.92-s mean field vector. |
| magnetic_field_magnitude | time | nT |  |  | UTC, interval_start, 81.92 s | data_quality |  | GSFC magnetometer 81.92-s mean field magnitude. |

## explorer35 / orbit

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| position_sse | time, component | km |  | SSE | UTC, interval_start, 81.92 s |  |  | Spacecraft position relative to the Moon's center, given with each magnetometer average. |
| position_gse | time, component | km |  | GSE | UTC, interval_start, 81.92 s |  |  | Spacecraft position relative to Earth's center, given with each magnetometer average. |

## explorer35 / plasma

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC |  |  | Faraday cup solar wind ion density. |
| velocity | time, component | km/s |  | GSE | UTC |  |  | Faraday cup solar wind flow velocity. |
| flow_speed | time | km/s |  |  | UTC |  |  | Faraday cup solar wind flow speed. |
| thermal_speed | time | km/s |  |  | UTC |  |  | Faraday cup solar wind ion thermal speed. |

## ace / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, interval_start, 16 s | data_quality |  | MAG 16-second mean magnetic field vector. |
| magnetic_field_magnitude | time | nT |  |  | UTC, interval_start, 16 s | data_quality |  | Provider's mean field magnitude. |

## ace / swepam

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC, interval_start, 64 s |  |  | SWEPAM proton number density. |
| velocity | time, component | km/s |  | GSE | UTC, interval_start, 64 s |  |  | SWEPAM solar wind velocity. |
| proton_speed | time | km/s |  |  | UTC, interval_start, 64 s |  |  | SWEPAM solar wind bulk speed. |
| radial_proton_temperature | time | K |  |  | UTC, interval_start, 64 s |  |  | SWEPAM radial component of the proton temperature. |
| spacecraft_position | time, component | km |  | GSE | UTC, interval_start, 64 s |  |  | ACE position relative to Earth's center at the SWEPAM observation time. |

## dscovr / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, interval_center, 1 s | data_quality |  | MAG 1-second mean magnetic field vector. |
| magnetic_field_magnitude | time | nT |  |  | UTC, interval_center, 1 s | data_quality |  | MAG 1-second mean field magnitude. |
| magnetic_field_rtn | time, component | nT |  | RTN | UTC, interval_center, 1 s | data_quality |  | MAG 1-second mean magnetic field vector. |

## dscovr / fc

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC, interval_center, 60 s | data_quality |  | Faraday cup solar wind proton density. |
| velocity | time, component | km/s |  | GSE | UTC, interval_center, 60 s | data_quality |  | Faraday cup solar wind proton velocity. |
| thermal_speed | time | km/s |  |  | UTC, interval_center, 60 s | data_quality |  | Most probable proton thermal speed, roughly perpendicular to the Sun direction. |
| proton_temperature | time | K |  |  | UTC, interval_center, 60 s | data_quality |  | Proton temperature from the same thermal width as thermal_speed. |

## dscovr / orbit

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| spacecraft_position | time, component | km |  | GSE | UTC, instant |  |  | Predicted DSCOVR position relative to Earth's center. |
| moon_position | time, component | km |  | GSE | UTC, instant |  |  | Moon position relative to Earth's center. |

## geotail / mgf

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, 3 s |  |  | MGF 3-second magnetic field (Bz offset not removed). |
| magnetic_field_gsm | time, component | nT |  | GSM | UTC, 3 s |  |  | MGF 3-second magnetic field (Bz offset not removed). |
| spacecraft_position | time, component | Re |  | GSE | UTC, 3 s |  |  | Geotail position relative to Earth's center. |
| spacecraft_position_gsm | time, component | Re |  | GSM | UTC, 3 s |  |  | Geotail position relative to Earth's center. |

## geotail / swa

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC, interval_center, 48 s |  |  | SWA ion number density (protons, no helium). |
| velocity | time, component | km/s |  | GSE | UTC, interval_center, 48 s |  |  | SWA ion bulk flow velocity (protons in the solar wind). |
| ion_temperature | time | K |  |  | UTC, interval_center, 48 s |  |  | SWA ion average kinetic temperature. |

## geotail / hpa

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ion_density | time | cm^-3 |  |  | UTC, interval_center, 72 s |  |  | HPA hot plasma ion number density. |
| ion_velocity | time, component | km/s |  | GSE | UTC, interval_center, 72 s |  |  | HPA hot plasma ion bulk flow velocity. |
| ion_temperature | time | K |  |  | UTC, interval_center, 72 s |  |  | HPA hot plasma ion kinetic temperature. |
| electron_density | time | cm^-3 |  |  | UTC, interval_center, 72 s |  |  | HPA hot plasma electron number density. |
| electron_temperature | time | K |  |  | UTC, interval_center, 72 s |  |  | HPA hot plasma electron kinetic temperature. |

## imp8 / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | GSE | UTC, 15.36 s |  |  | 15.36-s mean magnetic field vector. |
| magnetic_field_gsm | time, component | nT |  | GSM | UTC, 15.36 s |  |  | 15.36-s mean magnetic field vector. |
| magnetic_field_magnitude | time | nT |  |  | UTC, 15.36 s |  |  | 15.36-s mean of \|B\|. |
| solar_wind_flag | time |  |  |  | UTC, 15.36 s |  |  | 0 when IMP 8 is in the solar wind, 1 otherwise. |

## imp8 / orbit

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| spacecraft_position | time, component | Re |  | GSE | UTC, 15.36 s |  |  | IMP 8 position relative to Earth's center, given with each field average. |
| spacecraft_position_gsm | time, component | Re |  | GSM | UTC, 15.36 s |  |  | IMP 8 position relative to Earth's center, given with each field average. |

## imp8 / plasma

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| proton_density | time | cm^-3 |  |  | UTC |  |  | Fit-based proton number density. |
| flow_speed | time | km/s |  |  | UTC |  |  | Fit-based proton flow speed. |
| thermal_speed | time | km/s |  |  | UTC |  |  | Fit-based proton most-probable thermal speed. |
| flow_angle_ew | time | deg |  |  | UTC |  |  | Fit-based proton east-west flow angle, aberration corrected. |
| region | time |  |  |  | UTC |  |  | 1 solar wind, 2 solar wind or magnetosheath, 3 magnetosheath or magnetosphere. |

## im1 / rolses

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| power_spectral_density | time, frequency | mV^2/(m^2 Hz) |  |  | UTC |  |  |  |
| voltage | time, frequency | mV |  |  | UTC |  |  |  |

## blue_ghost / lms

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | Blue Ghost local east-north-up | UTC |  |  | Calibrated LMS magnetic field in local east, north and up components. |
| electric_field | time, component | mV/m |  | Blue Ghost local east-north-up | UTC |  |  | Calibrated horizontal LMS electric field derived from differential voltages. |

## chandrayaan1 / sara.swim

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| scaling_counts | time, scaling_bin | count |  |  |  |  |  | SARA EDR scaling matrix values in archive column order. |
| accumulation_counts | time, accumulation_bin | count |  |  |  |  |  | SARA EDR accumulation matrix values in archive column order. |

## chandrayaan1 / sara.cena

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| scaling_counts | time, scaling_bin | count |  |  |  |  |  | SARA EDR scaling matrix values in archive column order. |
| accumulation_counts | time, accumulation_bin | count |  |  |  |  |  | SARA EDR accumulation matrix values in archive column order. |

## lunar_prospector / mag

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| magnetic_field | time, component | nT |  | SSE | UTC |  | b | 5-s magnetic field in selenocentric solar ecliptic (SSE) coordinates. |
| magnetic_field_sel | time, component | nT |  | SEL | UTC |  |  | 5-s magnetic field in selenographic (SEL) Cartesian coordinates. |
| magnetic_field_rms | time | nT |  |  | UTC |  |  | RMS deviation of the field within each 5-s average. |
| position | time, component | km |  | SSE | UTC |  |  | Spacecraft position from the Moon centre in SSE. |
| position_sel | time, component | km |  | SEL | UTC |  |  | Spacecraft position from the Moon centre in SEL. |

## lunar_prospector / er

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| electron_flux | time, energy_bin | 1/(cm^2 s sr eV) |  |  | UTC |  |  | ~80-s omnidirectional differential electron number flux in 15 energy bins; 'energy' is the (time, energy_bin) table in effect, in eV. |
| electron_flux_high_res | time, energy_bin | 1/(cm^2 s sr eV) |  |  | UTC |  |  | ~5-s omnidirectional electron number flux in two changing energy bins. |
| electron_flux_3d | time, energy_bin, look | 1/(cm^2 s sr eV) |  |  | UTC |  |  | 3-D electron spectra (15 energies x 88 look directions per ~80-s spectrum) with theta, phi, velocity pitch angle and the despun-spacecraft field. |

## moon / surface

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dem | lat, lon | m | float64 | Moon body-fixed |  |  | elevation, height | Digital elevation model on a body-fixed lunar grid. |
| svm | lat, lon | nT | float64 | Moon body-fixed |  |  | surface_vector_map, svm_tsunakawa2015, tsunakawa_svm2015, svm_ravat2020, lunar_magnetic_anomaly | Lunar crustal magnetic field at the surface: the Tsunakawa 2015 surface vector map (total field) or the Ravat 2020 model (selectable component). |
| shadow | lat, lon | fraction | float64 | Moon body-fixed |  |  | shadow_map, shadow_fraction | Shadow or shadow-fraction map computed with SZA-threshold or terrain-ray DEM horizon classification. |
| illumination | lat, lon | fraction | float64 | Moon body-fixed |  |  | illumination_map, visibility | Illumination or visibility fraction derived from solar geometry. |
| sza | lat, lon | deg | float64 | Moon body-fixed |  |  | solar_zenith_angle | Solar zenith angle on the lunar surface. |
| surface_temperature | lat, lon | K | float64 | Moon body-fixed |  |  |  | Diviner GCP bolometric brightness temperature in one local-time bin. |

## omni / hro_5min

| name | dims | units | dtype | frame | time | quality | aliases | description |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| velocity | time, component | km/s | float64 | GSE | UTC, interval_start, 300 s |  |  | Solar-wind bulk velocity vector at the bow-shock nose; NASA removes the mean Earth aberration from Vy |
| magnetic_field | time, component | nT | float64 | GSE | UTC, interval_start, 300 s |  |  | Mean interplanetary magnetic field vector |
| speed | time | km/s | float64 |  | UTC, interval_start, 300 s |  |  | Flow speed |
| density | time | cm^-3 | float64 |  | UTC, interval_start, 300 s |  |  | Proton density |
| pressure | time | nPa | float64 |  | UTC, interval_start, 300 s |  |  | Flow pressure |
| timeshift | time | s | float64 |  | UTC, interval_start, 300 s |  |  | Shift applied by NASA from the observing spacecraft to the bow-shock nose |
| bsn_x | time | Re | float64 | GSE | UTC, interval_start, 300 s |  |  | Bow-shock nose x position used for the NASA time shift |
