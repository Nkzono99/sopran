# ACE MAG and SWEPAM

ACE observes the solar wind near the Sun–Earth L1 point. Install `sopran[ace]` to read 16-second MAG magnetic fields and 64-second SWEPAM plasma measurements at spacecraft observation times. [NASA CDAWeb dataset descriptions](https://cdaweb.gsfc.nasa.gov/misc/NotesA.html)

```python
import sopran as spn

view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T00:15"))
field = view.ace.mag.magnetic_field.load()
density = view.ace.swepam.proton_density.load()
field.where(field.to_xarray().data_quality == 0).plot()
```

| Endpoint under `view.ace` | CDF variable | Dimensions | Units and frame |
|---|---|---|---|
| `mag.magnetic_field` | `BGSEc` | time, component | nT, GSE |
| `mag.magnetic_field_magnitude` | `Magnitude` | time | nT |
| `swepam.proton_density` | `Np` | time | cm⁻³ |
| `swepam.velocity` | `V_GSE` | time, component | km/s, GSE |
| `swepam.proton_speed` | `Vp` | time | km/s |
| `swepam.radial_proton_temperature` | `Tpr` | time | K |
| `swepam.spacecraft_position` | `SC_pos_GSE` | time, component | km, Earth-centered GSE |

The MAG team calculates `Magnitude` by averaging the field magnitude over the interval. `field.vector_magnitude()` takes the norm of the three averaged components. The two can differ when the field changes direction within an interval. [ACE MAG averaging conventions](https://cdaweb.gsfc.nasa.gov/pub/data/ace/mag/mag_l2desc.html)

The Store keeps the daily NASA SPDF `AC_H0_MFI` and `AC_H0_SWE` CDFs under `raw/ace/nasa-spdf/`, preserving the archive's instrument, product and year directories. Use `load(download="never")` to read previously acquired files from your local or shared Store. [Store sharing](../guide/store-sync.md)

CDF fill values become NaN. MAG retains the native `Q_FLAG` as the `data_quality` coordinate. Zero means good, 1 marks a spacecraft maneuver and subsequent nutation, and 2 marks bad or missing data. Apply a quality selection explicitly as in the example.

Time selection uses UTC interval starts and excludes the stop time. When comparing with lunar observations, estimate the travel time from L1 separately. For solar wind shifted to Earth's bow shock, see [OMNI](omni.md).
