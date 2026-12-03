# Working With Arrays

An endpoint's `load()` returns a `SopranArray`: an `xarray.DataArray` with the variable name, schema (dimensions, units, frame),
time range, source files, and processing history attached. This page covers selecting, reducing, rebinning, converting to tables, and saving.
Plotting is in [Plotting](plotting.md), and matching another instrument's times is in [Time Alignment](alignment.md).

## Inspect the contents

```python
flux = spn.kaguya.esa1.energy_flux.load(time)

flux.info()       # name, dimensions, time range, units
flux.schema       # VariableSchema (dimensions, units, frame, aliases)
flux.trange       # loaded time range (TimeRange)
flux.files        # source files
flux.metadata     # type, name, time range, schema, sources, and processing history
flux.xr           # the underlying xarray.DataArray
```

`metadata` is JSON-ready and is used as provenance whenever figures or Store datasets are saved.

## Missing data reasons

When part of the requested interval has no data, `load()` records a reason for each retrieval unit (day, month, file) in `availability`.
Values that exist but are missing or removed by quality flags stay in the array as NaN; only units without any data are listed here.

```python
fgm = spn.artemis.p1.fgm.magnetic_field.load(spn.period("2011-07-01", "2011-07-04"), download="never")
fgm.availability.summary()        # '1 missing (not_downloaded 1)'
fgm.missing                       # (MissingUnit(time=..., reason='not_downloaded', provider_path=...),)
fgm.metadata["availability"]      # JSON-serializable
```

| Reason | Meaning |
|---|---|
| `not_downloaded` | Not in the Store, and `download="never"` prevented retrieval |
| `not_in_archive` | The provider has no file for the unit |
| `outside_coverage` | Outside the observation period of the mission or product |
| `no_records` | The file exists but has no records in the requested interval |
| `manual_acquisition` | Requires manual acquisition |

`missing=` chooses what happens when units are missing. The default `"empty"` only records the reasons, `"warn"` emits a warning,
and `"error"` raises `DatasetNotFoundError`. To see which files are already local before loading, use `plan()`
([Exploring Data](../start/explore.md)).

## Select and reduce

Common xarray operations are available on `SopranArray` directly. They return a `SopranArray`, and the schema's dimensions follow the result.

```python
band = flux.isel(energy=slice(4, 12)).mean("energy")
positive = flux.where(flux.xr > 0)
hour = flux.sel(time=slice("2008-02-01T03:00", "2008-02-01T04:00"))
```

Use `resample` to average in time.

```python
ten_min = flux.resample(time="10min").mean()     # mean, sum, median, max, first, last
```

For anything else, drop to xarray through `flux.xr`. The result is a plain `DataArray` without units or sources.

## Rebin

`rebin` re-aggregates any axis with numeric coordinates onto given bin edges. The same call works for energy,
pitch angle, frequency, and map longitude or latitude.

```python
coarse = flux.rebin(axis="energy", bins=[10, 30, 100, 300, 1000], reduction="mean")

# several axes at once with a mapping (pas is a pitch-angle spectrum)
pas.rebin(bins={
    "energy": [10, 100, 1000, 10000],
    "pitch_angle": [0, 30, 60, 90, 120, 150, 180],
})
```

`reduction` defaults to `"sum"`. Counts add up; use `"mean"` for quantities such as flux that should be averaged.
`"median"`, `"min"`, `"max"`, and `"count"` are also available.

## Find vector magnitudes and minimum-variance directions

Minimum variance analysis (MVA) identifies the direction of least variation across a field rotation. The same methods work on any time series with three orthogonal Cartesian components. [PySPEDAS MVA](https://pyspedas.readthedocs.io/en/stable/coords.html#minimum-variance-mva-coordinates)

```python
view = spn.view(time=spn.period("2008-02-01T00:00", "2008-02-01T00:15"))
field = view.ace.mag.magnetic_field.load()
good = field.where(field.to_xarray().data_quality == 0)
strength = good.vector_magnitude()                # SopranArray with original units and times
mva = good.minimum_variance()                     # xarray.Dataset
normal = mva.basis.sel(axis="minimum")             # unit vector in the source frame
normal_component = mva.rotated.sel(axis="minimum")
```

MVA gives equal weight to each complete finite vector and calculates the covariance about their mean, dividing by the number of valid records (at least three). The `eigenvalue` array is ordered from maximum to minimum variance. Each row of `basis` is an axis. The `rotated` series projects the original, uncentered observations onto those axes. Incomplete vectors give NaN for both their magnitude and their projections and can be identified with `valid_sample`.

The largest absolute component of each outer axis is positive. The intermediate axis completes the right-handed basis. Standard component labels are ordered x, y, z. Other Cartesian systems use input component order. When an eigenvalue gap is at most 64 times float64 machine epsilon times the largest eigenvalue, affected axes have `axis_resolved=False` and NaN directions and projections. This flag identifies numerical degeneracy. To interpret the minimum axis as a boundary normal, also examine eigenvalue separation and sensitivity to interval selection.

## Processing history

`rebin`, `resample`, `peak_trace`, `resample_like`, `transform`, and `vector_magnitude` append the operation and its arguments to
`metadata["operations"]`.

```python
coarse.metadata["operations"]
# [{'operation': 'rebin', 'parameters': {'axis': 'energy', 'bins': [10.0, ...], 'reduction': 'mean'}}]
```

The history is carried into `quicklook()` records and into the Store manifest (`parameters.operations`) written by `write_parquet()`.
`sel`, `isel`, `mean`, and `where` update the dimensions but do not add history entries.

## Convert to tables

| Call | Returns |
|---|---|
| `to_xarray()` | `xarray.DataArray` |
| `to_polars(layout=...)` | `polars.DataFrame` |
| `to_pandas(layout=...)` | `pandas.DataFrame` |

`layout` sets the table shape.

| `layout` | Shape |
|---|---|
| `"auto"` (default) | `"array"` for three or more dimensions, otherwise `"long"` |
| `"array"` | One row per time; the remaining dimensions go into one `pl.Array` column |
| `"long"` | Fully expanded long table with one column per dimension coordinate |

`"long"` has one row per element, so a full day of PACE `time × energy × look` becomes very large.
By default more than ten million rows raise an error. Change the limit with `max_rows`, or lift it with `allow_large=True`.
For instrument-level PACE results, `esa1.to_polars("counts", reduce_look="sum")` sums over `look` first.

## Save to Parquet

Save one array as a Store dataset with `write_parquet`.

```python
record = coarse.write_parquet(store, dataset_id="analysis.esa1.coarse_flux", layer="features")
record.scan().collect()
```

A manifest, schema, and catalog are written with it, and `store.scan_dataset(...)` reads it back.
Writing stops if the dataset exists; pass `overwrite=True` to replace or `append=True` to add.
For long periods saved per day, [Batch Pipelines](pipeline.md) fits better.
Which Store layer to use is described in [Storing Data](store.md).
