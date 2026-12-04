# Using Data SOPRAN Does Not Ship

Data from missions that SOPRAN does not ship can be placed in the Store from your own script and handled with SOPRAN arrays, storage, matching and plotting.
This page shows the two stages (use only the Store, then register a data source) with daily CSV magnetic field files obtained by hand.
The module has the same shape as a built-in mission, so adding it to SOPRAN later means moving it to `src/sopran/missions/` ([Adding a Data Source](../development/extending.md)).

## Stage 1: place files in the Store and read them

Raw files live at `raw/<mission>/<provider>/<provider_path>`, as for built-in missions; `provider_path` is the file's path at its provider.
`spn.ArchiveFiles` decides this location. Give it the base URL of a provider reachable over HTTPS, or an empty string for one that is not.

```python
files = spn.ArchiveFiles(store, "my_mission", "team", "")      # files obtained by hand
files = spn.ArchiveFiles(store, "my_mission", "nasa-spdf", "https://spdf.gsfc.nasa.gov/pub/data/my_mission/")
```

`import_file()` copies a file obtained by hand into the Store. It writes a temporary file, puts it in place and records the checksum in the sidecar JSON.
The original file is left unchanged and its location is not recorded. A different file already at the same place raises `FileExistsError` unless `overwrite=True`.

```python
files.import_file("~/Downloads/mag_20200101.csv", "mag/2020/mag_20200101.csv")
```

With an empty base URL, files missing from the Store are `manual` in `plan()` and come back from `resolve()` with the reason `manual_acquisition`.
With a base URL, `resolve()` retrieves them according to the download policy.

| Call | Returns |
|---|---|
| `files.planned(provider_path, time=...)` | `PlannedFile` (`local`, `shared`, `remote`, `manual`) |
| `files.resolve(provider_path, download=...)` | `FileResult`; when `path` is `None`, `missing_unit(time)` gives the reason |
| `files.import_file(source, provider_path)` | `Path` inside the Store |
| `store.import_raw_file(source, mission=, provider=, provider_path=)` | `RawFileRecord` (without `ArchiveFiles`) |

To read, build an `xarray.DataArray` with your own reader and wrap it in `spn.SopranArray`. With units, frame and time meaning in the schema (`spn.VariableSchema`),
[array operations](arrays.md), [plotting](plotting.md), [matching](matching.md) and [storage](store.md) work as for built-in data.
Source files passed as `files=` are kept in the provenance of saved datasets as Store-relative paths, and `store.verify_dataset()` checks them as inputs.

```python
array = spn.SopranArray("magnetic_field", time, FIELD, (path,), xr=data)
array.write_parquet(store, mission="my_mission", instrument="mag")   # normalized/my_mission/mag/magnetic_field
```

No data source registration is needed up to here.

## Stage 2: register a data source

For repeated use, write mission, instrument and endpoint classes and register them with `spn.register_source()`.
Then `spn.my_mission`, `view.my_mission`, `case.my_mission` and `spn.load("my_mission.mag.magnetic_field", time)`
take the time range, Store and download policy from the `View`, like built-in missions.

The following module is a complete data source with one endpoint that reads daily CSV files.

```python
# my_mission.py
from __future__ import annotations

import pandas as pd
import xarray as xr

import sopran as spn
from sopran.core.config import resolve_download_mode

FIELD = spn.VariableSchema(
    "magnetic_field",
    ("time", "component"),
    "nT",
    frame="MSO",
    description="Magnetometer 1-minute averages.",
    time_scale="UTC",
    time_reference="interval_center",
    integration_seconds=60.0,
)
MAG = spn.InstrumentSchema("my_mission", "mag", (FIELD,))


def daily_file(label: str) -> str:
    """Path of one day's file at the provider: mag/2020/mag_20200101.csv."""
    return f"mag/{label[:4]}/mag_{label.replace('-', '')}.csv"


class MagneticField(spn.Documented):
    title = "My mission MAG magnetic field"
    description = "1-minute magnetic field vectors (nT, MSO) from daily CSV files."
    example_code = 'b = spn.my_mission.mag.magnetic_field.load(spn.day("2020-01-01"))'

    def __init__(self, mission: MyMission) -> None:
        self.mission = mission

    def schema(self) -> spn.VariableSchema:
        return FIELD

    def plan(self, time: spn.TimeRange | None = None) -> spn.LoadPlan:
        time = time or self.mission.time
        if time is None:
            return spn.LoadPlan("my_mission.mag.magnetic_field", notes=("Give a time range.",))
        files = tuple(
            self.mission.files.planned(daily_file(label), time=spn.day(label))
            for label in time.days()
        )
        return spn.LoadPlan("my_mission.mag.magnetic_field", time, files)

    def load(
        self, time: spn.TimeRange | None = None, *, missing: str = "empty"
    ) -> spn.SopranArray:
        time = time or self.mission.time
        if time is None:
            raise ValueError("Give a time range, e.g. load(spn.day('2020-01-01'))")
        frames, paths, units = [], [], []
        for label in time.days():
            result = self.mission.files.resolve(daily_file(label), download=self.mission.download)
            if result.path is None:
                units.append(result.missing_unit(spn.day(label)))
                continue
            frames.append(pd.read_csv(result.path, parse_dates=["time"]))
            paths.append(result.path)
        table = pd.concat(frames) if frames else pd.DataFrame(columns=["time", "bx", "by", "bz"])
        start, stop = (pd.Timestamp(edge).tz_convert(None) for edge in (time.start, time.stop))
        table = table[(table.time >= start) & (table.time < stop)]  # half-open [start, stop)
        data = xr.DataArray(
            table[["bx", "by", "bz"]].to_numpy(dtype=float),
            dims=FIELD.dims,
            coords={"time": table.time.to_numpy(dtype="datetime64[ns]"), "component": ["x", "y", "z"]},
            attrs={"units": FIELD.units, "frame": FIELD.frame},
        )
        availability = spn.Availability(time, tuple(units))
        availability.report(missing, label="my_mission.mag.magnetic_field")
        return spn.SopranArray(
            FIELD.name, time, FIELD, tuple(paths), xr=data, availability=availability
        )


class Mag(spn.Documented):
    title = "My mission MAG"
    description = "Fluxgate magnetometer."
    example_code = "spn.my_mission.mag.magnetic_field.info()"

    def __init__(self, mission: MyMission) -> None:
        self.magnetic_field = MagneticField(mission)

    def schema(self) -> spn.InstrumentSchema:
        return MAG


class MyMission(spn.Documented):
    title = "My mission"
    description = "Data from a mission that SOPRAN does not ship."
    example_code = "spn.my_mission.endpoints()"

    def __init__(
        self,
        *,
        store: spn.Store | None = None,
        download: str | None = None,
        time: spn.TimeRange | None = None,
    ) -> None:
        self.store = store or spn.Store()
        self.download = resolve_download_mode(download)
        self.time = time
        # An empty base URL: files come by hand and are placed with import_file().
        self.files = spn.ArchiveFiles(self.store, "my_mission", "team", "")
        self.mag = Mag(self)

    @classmethod
    def from_view(cls, view: spn.View) -> MyMission:
        return cls(store=view.project.store, download=view.context.download, time=view.time)

    def endpoints(self) -> dict[str, MagneticField]:
        return {"mag.magnetic_field": self.mag.magnetic_field}


spn.register_source("my_mission", MyMission.from_view)
```

Importing the module registers it.

```python
import sopran as spn
import my_mission

spn.config.use(store="/path/to/sopran_data")
spn.my_mission.files.import_file("mag_20200101.csv", my_mission.daily_file("2020-01-01"))

field = spn.view(time=spn.day("2020-01-01")).my_mission.mag.magnetic_field.load()
field.plot()
```

### Requirements

| Item | Content |
|---|---|
| Exploration | `info()`, `guide()`, `example()` at every level, `schema()` on instruments and endpoints, `plan()` and `load()` on endpoints, `endpoints()` on the source. Inheriting `spn.Documented` builds the first three from `title`, `description`, `example_code` (and an optional `docs_url`) |
| `plan()` | Returns a `LoadPlan` without arguments and does not contact the provider |
| `load()` | Uses the `View` time range when `time` is omitted. Lists days without data in `spn.Availability` with reasons and keeps missing measurements as NaN |
| Contract check | `sopran.core.contract.contract_problems("my_mission", source)` returns an empty list |

`register_source()` takes a callable such as `MyMission.from_view`, or a string such as `"my_mission:MyMission.from_view"` that is imported on first use.
Registration lasts for the Python process, so other processes and batch jobs import the module first.
Registering a different factory under a taken name raises `ValueError`, which reveals a clash with a built-in source.

## Limitations

- Registrations do not persist across processes (no entry points or config file).
- Dataset IDs `<mission>.<instrument>.<product>` share one namespace with built-in sources. If a mission of the same name is added to SOPRAN later, datasets under `normalized/` and other layers can overlap.
- `guide()` returns the same text in Japanese and English.
