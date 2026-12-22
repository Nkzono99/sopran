# Solar Orbiter MAG and SWA-PAS

Solar Orbiter travels between 0.28 and 1 au and observes the solar wind of the inner heliosphere. Install `sopran[solar-orbiter]` to read the 1-minute MAG magnetic field and the SWA-PAS proton moments at the provider's times. [NASA CDAWeb dataset descriptions](https://cdaweb.gsfc.nasa.gov/misc/NotesS.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2022-03-10T00:00", "2022-03-10T06:00"))
field = view.solar_orbiter.mag.magnetic_field.load()
good = field.where(field.to_xarray().data_quality >= 3)
density = view.solar_orbiter.swa.proton_density.load()
spn.stack(good.lines(components="rtn"), density.line()).plot()
```

| Endpoint under `view.solar_orbiter` | Provider dataset | CDF variable | Dimensions | Units and frame |
|---|---|---|---|---|
| `mag.magnetic_field` | `SOLO_L2_MAG-RTN-NORMAL-1-MINUTE` | `B_RTN` | time, component (r, t, n) | nT, RTN |
| `swa.proton_density` | `SOLO_L2_SWA-PAS-GRND-MOM` | `N` | time | cm⁻³ |
| `swa.velocity` | `SOLO_L2_SWA-PAS-GRND-MOM` | `V_RTN` | time, component (r, t, n) | km/s, RTN |
| `swa.temperature` | `SOLO_L2_SWA-PAS-GRND-MOM` | `T` | time | eV |
| `swa.temperature_rtn` | `SOLO_L2_SWA-PAS-GRND-MOM` | `TxTyTz_RTN` | time, component (r, t, n) | eV, RTN |
| `swa.spacecraft_velocity` | `SOLO_L2_SWA-PAS-GRND-MOM` | `V_SOLO_RTN` | time, component (r, t, n) | km/s, RTN |

The Store keeps the daily NASA SPDF CDFs (`mag/science/l2/rtn-normal-1-minute/`, `swa/science/l2/pas-grnd-mom/`) under `raw/solar_orbiter/nasa-spdf/`, preserving the archive's directories. [Store sharing](../guide/store-sync.md)

CDF fill values become NaN. The MAG `data_quality` coordinate is the provider's `QUALITY_FLAG`: 0 bad data, 1 known problems, 2 survey quality, 3 publication quality, 4 excellent. Unlike other sources, larger values mean better quality. Nothing is removed automatically; apply a selection as in the example.

The PAS moments are computed on the ground from the proton part of the distribution. The provider's `quality_factor` is not read because the master CDF does not define it. The provider asks users to consult MSSL-UCL before using PAS data.

## Times and availability

PAS `Epoch` marks the center of the acquisition (`DELTA_PLUS_VAR` and `DELTA_MINUS_VAR` are both `Half_interval`), so the schema's `time_reference` is `interval_center`. The interval length varies by record, so there is no `integration_seconds`. MAG `EPOCH` stamps the 1-minute values, but the master CDF does not say where in the minute it lies, so it has no `time_reference`. Times and variables follow the [CDAWeb master CDFs](https://spdf.gsfc.nasa.gov/pub/software/cdawlib/0MASTERS/) `solo_l2_mag-rtn-normal-1-minute` and `solo_l2_swa-pas-grnd-mom`.

`plan()` returns the daily files a load reads and their Store status without network access. Days without data are kept in `data.missing` with a reason; days missing from the provider listing give `not_in_archive`.

When comparing observations made well inside 1 au with [ACE](ace.md), [Wind](wind.md) or [Parker Solar Probe](psp.md), account for the differences in heliocentric distance and longitude.
