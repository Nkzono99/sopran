# Matching Observations

To compare separate observations by time and position, such as a lander with an orbiter or upstream solar wind with
measurements near the Moon, use `spn.match`. For each reference time it selects one sample of the other observation and
records, row by row, that sample's time, the time difference, both positions and their distance, and why a row could not
be matched. Unlike `resample_like` in [Time Alignment](alignment.md), it never interpolates measured values and keeps every
reference time.

## Match in time

```python
import sopran as spn

time = spn.period("2025-03-03T19:00", "2025-03-03T19:05")
lms = spn.blue_ghost.lms.magnetic_field.load(time)           # reference (1 Hz)
fgm = spn.artemis.p1.fgm.magnetic_field.load(
    spn.period("2025-03-03T18:59:58", "2025-03-03T19:05:02")
)

result = spn.match(lms, fgm, tolerance="2s")
table = result.to_pandas()
table[result.matched]                                        # accepted rows
result.reason_counts()                                       # {'matched': ..., 'no_sample': ...}
```

The reference can be a `SopranArray` (its observation times), `spn.time_bins(...)` (bin centres), or a sequence of times.
Times are compared in UTC; observations in another time scale raise an error.
`method` chooses the sample.

| `method` | Sample |
|---|---|
| `"nearest"` | The nearest sample within `tolerance` whose value is not missing |
| `"containing"` | The sample whose integration interval contains the reference time |

Use `"containing"` for values that represent an interval, such as OMNI hourly values. The interval comes from the
`integration_time` coordinate, or from the schema's `integration_seconds` and `time_reference` (whether the time stamp
marks the start, centre, or end of the interval). Observations with neither raise an error.

## Result columns and reasons

| Column | Content |
|---|---|
| `reference_time` | Reference time (UTC) |
| `source_time` | Time of the selected sample; `NaT` without one |
| `dt_seconds` | `source_time - reference_time` in seconds |
| `source_index` | Position of the selected sample in the other observation's array; `-1` without one |
| `source_start`, `source_stop` | Integration interval of the selected sample with `"containing"` |
| `<name>`, `<name>_<component>` | Values of the sample; one column per vector component |
| `position_time` | Time at which the positions were evaluated |
| `reference_x_km` and so on | Positions of both observers in the common frame, when positions are given |
| `distance_km` | Distance between the observers |
| `reason` | Outcome of the row |

| `reason` | Meaning |
|---|---|
| `matched` | Accepted row |
| `missing_value` | A sample lies within the tolerance but its value is missing (NaN) |
| `no_sample` | The observation has data, but no sample within the tolerance or interval |
| `not_downloaded` and so on | The observation's file for that time is absent; the [missing-data reason](arrays.md#missing-data-reasons) of the load |
| `no_position` | One of the positions is unknown |
| `beyond_distance` | Farther than `max_distance_km` |

Rows rejected only by distance keep the sample's values and distance, so you can revisit the threshold. Select accepted
rows with `reason == "matched"`.

## Add positions and distances

```python
site = spn.blue_ghost.landing_site                           # landing site in a Moon body-fixed frame
probe = spn.artemis.p1.positions(spn.period("2025-03-03T18:59", "2025-03-03T19:06"))

frames = spn.FrameContext(spice_kernels=spn.frames.moon_spice_kernels())
result = spn.match(
    lms, fgm, tolerance="2s",
    reference_position=site, source_position=probe,
    context=frames,
)
```

In this five-minute interval, 278 of 300 LMS rows had both a field sample and a distance. There were 21 rows with `no_sample` and one with `no_position`. FGM includes the two-second tolerance on both sides. The ephemeris includes an extra minute at each end for interpolation. Set `max_distance_km` to apply a distance cutoff.

Positions are `spn.Positions`. They carry the frame, the origin (Moon or Earth centre), the time scale, and what the
position stands for (`spacecraft`, `landing_site`, `surface_point`, `subsatellite_point`, `footprint`). Build a fixed
point such as a landing site with `spn.Positions.surface_site(name, latitude_deg=..., longitude_deg=...)`; it is fixed only
in its own frame (`MOON_ME` by default).

Matching converts both observers to `frame` (the reference position's frame by default) and evaluates both positions at
the same instant (`position_time`: the time of the selected sample, or the reference time where no sample was found), so
the distance is the separation at that instant. With a common origin it does not depend on the frame. If the converted
positions do not share axes and origin, `FrameTransformError` is raised. Time-series positions are interpolated
linearly between neighbouring samples at most `position_max_gap` apart (default: twice the median sample spacing); wider
gaps give `no_position`. Frame changes and origin shifts follow [Coordinate Frames](frames.md).

## Save the result

```python
result.write_parquet("lms_artemis_20250303.parquet")         # match conditions in the Parquet metadata
result.write_dataset(spn.Store(), "analysis.lms_artemis.fgm") # as a Store dataset
result.metadata()
```

`metadata()` holds the method and tolerance; the other observation's units, frame, time scale, time reference, and
missing-data reasons; the common frame and origin; the definitions of both positions; and the input files. Saved files
carry the same content.
