# Geotail MGF and CPI

Geotail observed Earth's magnetotail and the surrounding magnetopause and solar wind. Install `sopran[geotail]` to read the MGF magnetic field and position at about 3 s, and moments from the CPI Solar Wind Analyzer (SWA) and Hot Plasma Analyzer (HPA), at the provider's times. [NASA CDAWeb dataset descriptions](https://cdaweb.gsfc.nasa.gov/misc/NotesG.html)

```python
import sopran as spn

view = spn.view(time=spn.period("1996-03-01T00:00", "1996-03-01T12:00"))
field = view.geotail.mgf.magnetic_field_gsm.load()
density = view.geotail.hpa.ion_density.load()
spn.stack(field.lines(components="xyz"), density.line()).plot()
```

| Endpoint under `view.geotail` | Provider dataset | CDF variable | Dimensions | Units and frame |
|---|---|---|---|---|
| `mgf.magnetic_field` | `GE_EDB3SEC_MGF` | `BGSE` | time, component | nT, GSE |
| `mgf.magnetic_field_gsm` | `GE_EDB3SEC_MGF` | `BGSM` | time, component | nT, GSM |
| `mgf.spacecraft_position` | `GE_EDB3SEC_MGF` | `XYZGSE` | time, component | Earth radii (Re), Earth-centered GSE |
| `mgf.spacecraft_position_gsm` | `GE_EDB3SEC_MGF` | `XYZGSM` | time, component | Earth radii (Re), Earth-centered GSM |
| `swa.ion_density` | `GE_H0_CPI` | `SW_P_Den` | time | cm⁻³ |
| `swa.velocity` | `GE_H0_CPI` | `SW_Vc` | time, component | km/s, GSE |
| `swa.ion_temperature` | `GE_H0_CPI` | `SW_T` | time | K |
| `hpa.ion_density` | `GE_HPAMOM_CPI` | `Density_i` | time | cm⁻³ |
| `hpa.ion_velocity` | `GE_HPAMOM_CPI` | `Velocity_i` | time, component | km/s, GSE |
| `hpa.ion_temperature` | `GE_HPAMOM_CPI` | `Temp_i` | time | K |
| `hpa.electron_density` | `GE_HPAMOM_CPI` | `Density_e` | time | cm⁻³ |
| `hpa.electron_temperature` | `GE_HPAMOM_CPI` | `Temp_e` | time | K |

The Store keeps the daily NASA SPDF CDFs (`mgf/edb3sec_mgf/`, `cpi/cpi_h0/`, `cpi/cpi_hpamom/`) under `raw/geotail/nasa-spdf/`, preserving the archive's directories. HPA file names mix upper and lower case, as in `ge_HPAmom_cpi_19960301_v01.cdf`, and SOPRAN uses them as they are. [Store sharing](../guide/store-sync.md)

CDF fill values become NaN. These datasets have no quality flag variable, so there is no `data_quality` coordinate.

## Caveats

- **The MGF Editor-B 3-second field still contains the Bz offset** (per the provider). Check how the offset affects your analysis before using the sign or size of Bz, for example in the weak magnetotail field or across the current sheet.
- SWA velocities are proton moments in the solar wind. The provider advises not to use the velocity and temperature when the density is below 0.3/cc because of poor counting statistics. Use HPA inside the magnetosphere.
- HPA moments target the hot magnetospheric plasma and include ion and electron densities and temperatures and the ion velocity.

## Times and availability

SWA and HPA `Epoch` is "Time, centered", so the schema declares `time_reference="interval_center"`. Records are about 48 s apart for SWA and 72 s for HPA; `integration_seconds` holds these nominal values. The MGF master CDF does not say which part of the interval `Epoch` marks, so its `time_reference` is empty (records about 3 s apart). Times and variables follow the `ge_edb3sec_mgf`, `ge_h0_cpi` and `ge_hpamom_cpi` [CDAWeb master CDFs](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/).

`plan()` lists, without network access, the daily files a load reads and their state in the Store. Days without data stay in `data.missing` with a reason. `outside_coverage` marks days before 1993-09-01 for MGF, 1992-09-28 for SWA and 1992-10-06 for HPA.

Geotail operations ended in 2022. Days missing from the provider's listing appear as `not_in_archive`.
