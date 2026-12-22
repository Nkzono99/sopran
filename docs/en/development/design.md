# Design Principles

These are the criteria for deciding SOPRAN's public API and internal implementation. Check new features and data sources against them.
The rules here are the ones the current implementation follows; decided plans and unimplemented ideas are kept in the last two sections.

## Intended experience

1. **Users learn the structure and meaning of the data while using it, even without prior expertise.** `spn.kaguya.esa1.energy_flux` reads as mission, instrument, and quantity,
   and types, completion, `info()`, units, frames, and time, energy, and viewing bins follow the same structure.
   File formats, distribution servers, and Rust implementation details never leak into quantity names.
2. **One path leads from the standard entry point to a figure.** A short call such as `plot(time)` goes through retrieval, calibration, storage, and reloading
   to a figure whose axes and colorbar show quantities and units. Automation never hides the applied corrections, input files, settings, or processing history,
   and missing data or model misfits are never replaced with other values.
3. **Source files and native bins stay reachable.** Results are not locked into processed values: source files (`files`) and records before calibration,
   rebinning, or time integration (such as PACE `pace`) remain in the loaded result.

## API contract

- **Getting attributes is discovery only.** Mission, instrument, variable, and Moon map attributes return lightweight objects
  and never download, decode, scan, or compute.
- **Work starts at a few well-defined points.** `load()` reads data, `compute()` derives products from inputs, and `plot()` draws figures.
  For pipelines these are `run()`, `collect()`, `scan()`, and `stream()`. An endpoint's `plot(time)` is a convenience that loads data;
  outputs meant to keep their conditions use `quicklook()`.
- **Every level offers the same discovery tools:** `info()` (short description), `guide()` (detailed description), `schema()` (machine-readable definition),
  `plan()` (plan before running), and `example()` (runnable example). A data source lists all its endpoints with their attribute paths through `endpoints()`,
  and `plan()` returns a `LoadPlan` everywhere: the files to read and whether each is local, in the shared directory, or only at the provider.
  `plan()` checks local files only and never contacts the provider. The Protocols in `sopran.core.contract` express this contract, and
  `tests/core/test_source_contract.py` checks it for every registered source.
- **Meaningful names are canonical.** Names such as `energy_flux` and `magnetic_field` are the primary form in docs, plot labels, and schemas;
  short names such as `eflux` and `b` are aliases listed by `info()`. Aliases not in the specification are not added.
- **Results carry types, units, frames, times, and bins.** Type boundaries with external libraries are explicit, and `Any` is not chained.
- **Configuration resolves in one place.** Process defaults use `spn.config.use()`, temporary changes `spn.config.using()`,
  and everything else resolves through existing settings, Projects, and Views. Only `resolve_store_roots()` decides the Store root
  and only `resolve_download_mode()` the download policy, so every entry point gets the same result. Creating a Store never changes global settings,
  and no per-instrument global state is introduced.
- **Data sources are added by registration.** Missions and bodies register themselves with `register_source()` in their own packages,
  and `core` never imports missions ([Adding A Data Source](extending.md)).

## Schemas live in code

Variable names, dimensions, units, data types, frames, and aliases are written in code as `InstrumentSchema` and `VariableSchema`.
`info()`, validation (`validate_schema`), the Store's `schema.json`, plot axis labels and default logarithmic scales (`log_scale`, `log_dims`),
and the [Schemas](../reference/schemas.md) page all come from them, which keeps hand-written tables and per-name special cases from drifting.

## Storage and reproducibility

- Processed data is saved and reloaded through the existing product and cache mechanisms. Cache keys come from settings and input content,
  so results under different settings are never reused as the same entry.
- File lookup goes through the Store, layouts, and providers; machine-specific absolute paths are never embedded in the package.
- The Store stays copyable with `rsync`. Manifests and catalogs contain only root-relative paths, and shard sidecars are the source of truth
  ([Moving A Store](../guide/store-sync.md)).
- Missing values, zeros, not-retrieved data, calibration state, and quality flags are kept distinct. Missing measured values stay in arrays as NaN;
  retrieval units (days, months, files) without any data are recorded with a reason (not downloaded, not in the archive, outside coverage,
  no records, manual acquisition) in the load result's `availability`.
- Source files live at `raw/<mission>/<provider>/<provider_path>`, where `provider_path` equals the file's path at the provider.
  Retrieval is concentrated in `ArchiveFiles`, which writes temporary files, replaces targets, and records sidecar JSON in one place.
  When the layout changes, missions register migration rules and `sopran-store migrate-raw` moves existing Stores.
- Schemas of saved datasets change even more carefully than the public API; incompatible changes bump the schema version.

## Dependencies

`import sopran` needs only `numpy` and `pandas`. Mission, map, and plotting dependencies are split into extras by use
and imported lazily on the path that needs them. Each extra lists only packages SOPRAN actually imports,
and `tests/packaging/test_project_metadata.py` checks that match. `pyproject.toml` is the source of truth for dependencies and build settings.

## Reuse existing libraries

Time-scale conversion, ephemerides and attitude, standard coordinate transforms, generic CDF and PDS reading, and unit conversion are not reimplemented.

| Area | Library |
|---|---|
| Body and spacecraft geometry, coordinate transforms | `spiceypy` |
| Geospace frames (GSE, GSM, SM) | `spacepy` (planned) |
| CDF | `cdflib` |
| Maps and DEMs | `rasterio` |
| Tables and Parquet | `polars`, `pyarrow` |
| Multidimensional arrays | `xarray` |
| Figures | `matplotlib`, `panel` |

Own implementations are allowed for mission-specific binary decoding, fixes for broken provider metadata, instrument calibrations missing from existing libraries,
and ports to Rust for performance. Even then, add tests against an external library or the official specification.
When matching SPEDAS behavior, record the source, units, and correction conditions ([License And Porting](license.md)).

## Rust extension boundary

Heavy deterministic processing (PACE decoding, pitch-angle binning, ER fits, field-line tracing) is delegated to the bundled Rust extension `sopran._native`.

- Data crosses between Python and Rust in coarse units (file groups, arrays, problems, batches), not per record or per bin.
- Results come back as regular Python types, and everyday APIs never expose the FFI.
- The backend name and settings are recorded for reproducibility and debugging.
- Before porting, small golden outputs are compared with a Python reference implementation or the official specification, and nothing silently falls back to Python.

## Isolating experiments

Unsettled models and analysis steps live in `sopran.experimental`, and the regular API never depends on them. Experiments still get types, units, and tests,
and their Store keys stay separate from regular products. No compatibility aliases or shims are added for unpublished APIs.
Individual research runs, comparison figures, and interpretations go to `working/`, not the public documentation ([Experimental](../experimental/index.md)).

## Package layout

| Location | Role |
|---|---|
| `src/sopran/core/` | Store, configuration, Project/Case/View, data types, Pipeline, plotting, time alignment |
| `src/sopran/missions/` | KAGUYA, ARTEMIS, THEMIS, MMS, Lunar Prospector, OMNI, ACE, Wind, Parker Solar Probe, Solar Orbiter, MAVEN, DSCOVR, Geotail, Explorer 35, IMP 8, Chandrayaan-1, Chandrayaan-3, Blue Ghost 1, Apollo, LADEE, and IM-1 readers, instruments, and product APIs |
| `src/sopran/bodies/moon/` | Moon products such as DEM, shadow, and SVM |
| `src/sopran/frames/`, `src/sopran/maps/` | Coordinate and time conversion, shared map types |
| `src/sopran/experimental/` | Experiments imported explicitly |
| `crates/sopran-native/` | Rust extension `sopran._native` |
| `tests/` | Regression tests built mostly on synthetic data and fixtures |
| `scripts/hpc/` | Supercomputer environment setup and job templates |
| `docs/` | Public documentation ([Writing Documentation](documentation.md)) |

## Exceptions and error messages

All exceptions derive from `SopranError` and also from a standard exception.

| Exception | Also derives from | When |
|---|---|---|
| `ConfigError` | `ValueError` | Invalid configuration value |
| `DatasetNotFoundError` | `LookupError` | Dataset or source file not found |
| `DownloadError` | `OSError` | Retrieval failed |
| `DecodeError` | `ValueError` | File could not be decoded |
| `SchemaError` | `ValueError` | Dimensions, data type, units, or frame do not match the schema |
| `FrameTransformError` | `ValueError` | Missing inputs for a coordinate transform, or unsupported transform |
| `PipelineError` | `RuntimeError` | No pipeline backend, or unsupported operation |
| `BackendError` | `RuntimeError` | Backend unavailable |

Error messages include, where possible, the failing endpoint or dataset ID, the available candidates, the next call to try (`info()` or `plan()`),
and which stage failed: retrieval, decoding, schema, or coordinate transform.

## Planned work

### Matching observations from multiple spacecraft with lunar surface data

Matching by time and position is implemented as `spn.match` and `spn.Positions` ([Matching Observations](../guide/matching.md)).
Each row keeps the source time, the time difference, both positions and their distance in a common frame, and the reason a row could not be matched.
Synthetic Blue Ghost 1 LMS and ARTEMIS data check the time differences and the distance from the probe to the landing site.
The items below are validation with real data and the lunar surface conditions to add to matching.

A single `View` will share the time range, region, and Store across orbiters, landers, and lunar maps.
Save reusable time ranges and regions in a `Case` and record the matching criteria in the provenance of each result. [Time, regions, and analysis context](../guide/views-cases.md)

1. **Preserve the original observations.** Keep observation times, native bins, and any integration intervals, positions, attitudes, and quality flags supplied by the archive.
   Record time scales, frames, and units.
   Share retrieval and Store provenance across PDS3 and PDS4. Each reader handles its instrument's calibration and quality conventions.
2. **Match in time and space separately.** Specify the reference times, allowed time offsets, and how integration intervals are handled when comparing time series.
   Reuse the existing resampling functions when matching by representative observation times. Transform positions into a common selenocentric frame at the observation times and evaluate the distance.
   Saved results retain the source times, time offsets, positions and frames used, and reasons for missing data or unmatched observations.
3. **Attach surface context to observations.** Express landing sites and surface observation locations in a Moon-fixed frame and sample `spn.moon` maps by latitude and longitude.
   Record how the surface location was defined, for example as an instrument footprint or a spacecraft subpoint.
   Cumulative products such as Diviner GCP provide context indexed by latitude, longitude, and local time.
   Use Diviner RDR, with observation times and measurement locations, for simultaneous temperature comparisons.

Start by matching KAGUYA PACE and Chandrayaan-1 SARA observations in a short interval with coverage from both missions.
For the lander comparison, select an interval with both Blue Ghost 1 LMS and ARTEMIS data and check the time offsets and the spacecraft's distance from the landing site.
Use the landing site to check that Diviner GCP temperatures can be sampled by latitude, longitude, and local time.

### Products and planned extensions

| Item | Contents | Main work |
|---|---|---|
| LRO Diviner | GCP brightness temperatures by local time and detector-level RDR observations | Match simultaneous observations by footprint and observation time. [Diviner maps and observations](../data/moon/diviner.md) |
| Blue Ghost 1 LMS | Calibrated 1 Hz magnetic and horizontal electric fields measured on the surface are implemented | Check the sampling rates needed for comparisons and the file sizes before adding higher-rate products. [LMS time series](../data/blue-ghost.md) |
| Chandrayaan-1 SARA (SWIM, CENA) | ESA PSA PDS3 EDRs load by orbit product | Verify flux calibration against the archive specification and the existing `irfpy.sara` implementation. [SARA EDRs](../data/chandrayaan1.md) |
| Wind SWE and MFI | SPDF `WI_K0_SWE` and `WI_H0_MFI` | Keep native solar wind times, SWE quality flags and MFI sample counts. [Wind](../data/wind.md) |
| Parker Solar Probe FIELDS and SWEAP | SPDF 1-minute magnetic field (RTN), SPC fits, SPAN-i partial moments and spectra | Keep Sun-centred positions and provider quality flags for comparison with the solar wind near 1 au. [Parker Solar Probe](../data/psp.md) |
| Solar Orbiter MAG and SWA-PAS | SPDF 1-minute magnetic field (RTN) and ground-computed proton moments | Keep the provider quality flag (larger is better) for comparison with Parker Solar Probe and the solar wind near 1 au. [Solar Orbiter](../data/solar-orbiter.md) |
| MMS FGM and FPI | SPDF survey field (GSE) and FPI fast ion and electron moments and spectra of the four spacecraft | Keep Earth-centred positions and provider quality flags; read only the FPI segment files that overlap the time range. [MMS](../data/mms.md) |
| MAVEN MAG, SWIA and SWEA | SPDF magnetic field (MSO), ion moments and spectra, electron spectra | Keep Mars-centred positions and provider quality flags for comparison with solar wind and near-Earth observations. [MAVEN](../data/maven.md) |
| Explorer 35 MAG and plasma | SPDF yearly ASCII tables (81.92-s field and positions, 3-min solar wind) | Read the fixed-width columns as the provider README defines them and keep Moon-centered positions in km. [Explorer 35](../data/explorer35.md) |
| IMP 8 MAG and MIT plasma | SPDF 15.36-s magnetic field (GSE, GSM) with position, MIT Faraday cup proton fits | Keep the provider region flags for 1973–2006 comparisons in the solar wind and magnetotail at about the Moon's distance. [IMP 8](../data/imp8.md) |
| Lunar Prospector ER | High-rate `ER_HI_TS` fluxes and pitch angles for 3-D distributions | Use the delivered energy tables and particle velocity directions. [Lunar Prospector](../data/lunar-prospector.md) |
| ARTEMIS | ESA mode-specific quality flags and Moon-centred SSE position | Preserve the timestamps for later alignment. [ARTEMIS](../data/artemis.md) |

### Additional orbital and surface products

For observations from different eras, such as Apollo and recent landers, match conditions such as local time, illumination, or altitude. Record the criteria in the result's provenance.

| Item | Initial products | Use in multi-spacecraft and lunar surface analysis |
|---|---|---|
| LADEE LDEX, NMS and UVS | Calibrated impact events, mass scans and UVS spectra | Retain LDEX UTC and quality, NMS integrations and mass-to-charge, and UVS wavelengths. Use SPICE for position and look direction. [LADEE](../data/lunar-observations.md) |
| Chandrayaan-3 RAMBHA-LP | Local reader for PDS4 tables downloaded from PRADAN | Verify voltage sweep ingestion on an example archive product and validate calibration before deriving density. [RAMBHA-LP](../data/lunar-observations.md) |
| Apollo 12 SWS and Apollo 14 CPLEE | 28-second solar wind parameters and electron and ion fluxes | Preserve ALSEP site coordinates, native times and analyzer-specific energies. [Apollo](../data/lunar-observations.md) |
| IM-1 ROLSES | Calibrated voltage and power spectral density | Select a mission phase and preserve the time and frequency of each DSP input. [ROLSES](../data/lunar-observations.md) |
| Lunar Prospector GRS and NS | Calibrated spectra and arrays, plus surface products | Sample elemental abundance and neutron counts through `spn.moon`. [Moon maps](../data/moon/index.md) |
| Chandrayaan-1 M³ | Level 2 reflectance and Level 1B pixel locations | Select a wavelength and use the swath's latitude and longitude to match temperatures, topography and field data. [M³](../data/chandrayaan1.md) |
| GRAIL | GL0420A spherical harmonic coefficients and radial gravitational acceleration | Record the model ID, normalization, reference radius and evaluation altitude. [Moon maps](../data/moon/index.md) |

## Ideas

The following are ideas, not promised.

- Interactive plotting (HoloViews, hvPlot, Datashader) and long-period quicklooks.
- `spacepy` and `astropy` coordinate transform backends.
- Moon map reprojection, shadows with penumbra, and faster `terrain_ray`.
- A mission-independent generic pipeline backend and Rust processing stages.
- Saving PACE viewing-direction and energy coordinate metadata.
