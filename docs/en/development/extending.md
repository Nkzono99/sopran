# Adding A Data Source

How to make a new mission's or body's data available through `spn.<name>`, `view.<name>`, and `spn.load("<name>...")`.
For an example with the full set of exploration methods (`info()`, `guide()`, `schema()`, `plan()`, `example()`), read `src/sopran/missions/artemis/` (ARTEMIS);
for a small retrieval through `core.spdf` and `core.archive.ArchiveFiles`, read `src/sopran/missions/ace/` (ACE). Reading them alongside this page helps.
For use in your own analysis only, write a module of the same shape and register it without changing SOPRAN ([Using Data SOPRAN Does Not Ship](../guide/custom-sources.md)).

## 1. Register

Each data source registers itself in its package's `__init__.py`. Because `core` never imports missions, registration happens on the mission side.

```python
# src/sopran/missions/<name>/__init__.py
from sopran.core.sources import register_source

register_source("<name>", "sopran.missions.<name>.mission:<Mission>.from_view")
```

The second argument is `"module:attribute.path"` and is imported on first use.
The registered factory receives a `View` and returns an object bound to that view's time range, download policy, and Store.

```python
class Mission:
    def __init__(self, *, store: Store | None = None, download: DownloadMode | None = None,
                 view: View | None = None) -> None:
        self.store = store or Store()
        self.download = resolve_download_mode(download)   # leave policy resolution to one place
        self.view = view

    @classmethod
    def from_view(cls, view: View) -> "Mission":
        return cls(store=view.project.store, download=view.context.download, view=view)
```

Once `src/sopran/__init__.py` imports the package, registration is complete, and `spn.<name>`, `view.<name>`, `case.<name>`, and `spn.load("<name>.…")` all use the same object.

That is all the runtime needs. For completion and type checking, also add these typed entry points (each only delegates, for example to `self.source("<name>")`):

- `src/sopran/__init__.py`: the class import, `<name>: <Mission>` inside `TYPE_CHECKING`, and `__all__`
- `View` in `src/sopran/core/view.py`, and `Project` and `Case` in `src/sopran/core/project.py`: a `<name>` property (imported only inside `TYPE_CHECKING`)

## 2. Write schemas

Write a `VariableSchema` per variable and group them in an `InstrumentSchema` per instrument. Units, dimensions, frames, and the meaning of times are defined here.

```python
DENSITY = VariableSchema(
    name="density", dims=("time",), units="cm^-3", description="Proton density.",
    time_scale="UTC", time_reference="interval_start", integration_seconds=60.0,
    quality="data_quality",
)
SCHEMA = InstrumentSchema(mission="<name>", instrument="<instrument>", variables=(DENSITY,))
```

`time_reference` says where the time stamp lies in the integration interval (`instant`, `interval_start`, `interval_center`,
`interval_end`), and `integration_seconds` is the nominal integration time. Products whose integration time varies per record
carry an `integration_time` coordinate in seconds. `spn.match(..., method="containing")` derives intervals from these.
`quality` names the coordinate that holds the provider's quality flags.

Mark quantities spanning many decades (fluxes, power spectral densities) with `log_scale=True`, and coordinates drawn on a log axis with `log_dims=("energy",)`.
Array and endpoint plots take their default logarithmic scales from these hints.

To list the schema in the reference, add it to `sopran.schema_docs.builtin_schemas()` and regenerate the page with
`python -m sopran.schema_docs`.

## 3. Build endpoints

Endpoints must not read files when they are merely retrieved as attributes. The exploration contract is the set of Protocols in
`sopran.core.contract` (`DataSource`, `Instrument`, `DataEndpoint`). Provide at least:

| Level | Method | Returns |
|---|---|---|
| Source | `endpoints()` | Mapping from attribute paths (`"mag.magnetic_field"`) to endpoints |
| Every level | `info()`, `guide(language=)`, `example()` | `InfoPage`; a `GuidePage` linking the public documentation (Japanese and English); a `GuidePage` with code to try |
| Instruments and endpoints | `schema()` | `InstrumentSchema` or `VariableSchema` |
| Endpoints | `plan(time=None, ...)` | `LoadPlan`. Checks local files only and never contacts the provider |
| Endpoints | `load(time=None, *, download=None, missing="empty", ...)` | `SopranArray` (`SopranTables` for products returned as one table per file). Use `view.time` when `time` is omitted; if neither exists, raise with an example |
| Endpoints | `plot(time=None, **kwargs)`, `line()`, `lines()`, `spectrogram()`, … | Figures and PlotStack panels |

Give every selector other than the time a default so that `plan()` works without arguments under a `View` with a time and a region.
`tests/core/test_source_contract.py` checks this contract for every registered source with network access disabled.

### Retrieve source files

Leave retrieval to `sopran.core.archive.ArchiveFiles`. Choose the base URL so that the file's path at the provider becomes the
`provider_path` of `raw/<mission>/<provider>/<provider_path>` and the base URL followed by it is the source URL.

```python
files = ArchiveFiles(store, "<name>", "<provider>", "https://example.org/archive/")
plan_entry = files.planned("data/2008/x_20080101.cdf", time=spn.day("2008-01-01"))  # for plan()
result = files.resolve("data/2008/x_20080101.cdf", download=policy)                 # for load()
result.path or result.missing_unit(spn.day("2008-01-01"))
```

`resolve()` writes to a temporary file, replaces the target, and records the URL and checksum in the sidecar JSON; on failure the
previous file stays. `check=` validates the content before replacement and `sha256=` compares it with registered content.
For versioned daily files, `resolve_versioned()` and the `sopran.core.spdf` helpers choose the newest local version, or else the newest
in the provider's listing.

### Record why data is missing

`load()` collects a `MissingUnit` per retrieval unit (day, month, file) and attaches them as `Availability` with
`SopranArray(availability=...)`. The reasons are `not_downloaded`, `not_in_archive`, `outside_coverage`, `no_records`, and
`manual_acquisition`. Finally call `availability.report(missing, label=dataset_id)` so that `missing="warn"` and `"error"` behave the same everywhere.

### Register migration rules when the layout changes

When earlier versions stored source files elsewhere, register a migration rule in the mission's module so that
`sopran-store migrate-raw` can move them.

```python
from sopran.core.raw_layout import prefix_rule, register_raw_layout_rule

register_raw_layout_rule(
    "<name>",
    prefix_rule("<name>/old", mission="<name>", provider="<provider>", base_url="https://example.org/archive/"),
)
```

Files whose sidecar `mission`, `provider`, and `provider_path` already describe the new location need no rule.

When caching derived products, derive `variant_id` from settings and input content (such as file checksums) without absolute paths
and register with `managed=True`.

## 4. Support Pipeline (when needed)

Subclass `PipelineBackend` and override only the operations you support. The endpoint's `pipeline(time)` returns a `Pipeline` with this backend attached.

```python
from sopran.core.pipeline import Pipeline, PipelineBackend

class MyBackend(PipelineBackend):
    def scan_pipeline(self, pipeline: Pipeline):
        ...   # return a polars.LazyFrame; stream(partition="day") is split from it automatically

    def run_pipeline(self, pipeline: Pipeline, *, mode, run_id, resume, only_failed, on_error, download):
        ...   # return a PipelineResult
```

Operations that are not overridden raise `PipelineError`. The PACE implementation is in `src/sopran/missions/kaguya/pipeline.py`.

## 5. Add documentation and tests

- Write the description returned by `guide()` in the package's `README.md` (English) and `README.ja.md`, and pass the public documentation URL to `GuidePage(url=...)`.
- Add a page under [Data](../data/index.md) in the public documentation, following the template in [Writing Documentation](documentation.md).
- Import optional dependencies lazily on the path that uses them and add them to an extra; `tests/packaging/test_project_metadata.py` checks that extras match actual imports.
- Test units, the distinction between missing values and zeros, missing-data reasons, half-open time ranges, cache keys, and migration from earlier layouts with synthetic data or fixtures.
