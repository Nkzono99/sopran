# Blue Ghost 1 LMS

`spn.blue_ghost.lms` reads the calibrated 1 Hz magnetic and electric fields from the Lunar Magnetotelluric Sounder on the Moon.
Install `sopran[blue-ghost]` to include the reading dependency.

| Entry point | Dimensions | Units | Components |
|---|---|---|---|
| `lms.magnetic_field` | `time, component` | nT | Local east, north, and up |
| `lms.electric_field` | `time, component` | mV/m | Local east and north |

```python
import sopran as spn

view = spn.view(time=spn.period("2025-03-03T19:00", "2025-03-03T19:10"))
lms = view.blue_ghost.lms
field = lms.magnetic_field.load()
spn.stack(lms.magnetic_field.lines(), lms.electric_field.lines()).plot()
```

Timestamps come from the calendar fields and fractional seconds. The published Unix seconds remain available as `unix_time_reported`.
The archive names the electric-field product “Calibrated Differential Voltages” and supplies the values in mV/m.
The result records the post-landing LROC location (18.5623°N, 61.8103°E, elevation −3.650 km). Pass `spn.blue_ghost.landing_site` to `spn.match` to measure separation from an orbiter.

SOPRAN stores the daily NASA PDS PPI science-phase CSVs under `raw/blue_ghost/pds-ppi/`. Use `plan()` to inspect retrieval URLs.
Days without files return empty results by default. Use `missing="warn"` or `"error"` to report them.
[LMS archive](https://pds.nasa.gov/ds-view/pds/viewBundle.jsp?identifier=urn:nasa:pds:clps_to_19d_lms&version=1.0) · [LROC post-landing image](https://lroc.im-ldi.com/images/1407)
