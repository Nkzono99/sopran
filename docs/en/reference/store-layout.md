# Store Layout

Directories and file formats of a Store. Usage is in [Storing Data](../guide/store.md),
and moving to another machine in [Moving A Store](../guide/store-sync.md).

```text
/path/to/sopran_data/
  raw/          source files from providers
  normalized/   standard instrument quantities
  features/     quantities derived by SOPRAN
  models/       calibration and model-fit results
  databases/    tables adopted per research topic
  cache/        regenerable temporary files (machine-local)
  registry/     search indexes (machine-local, generated)
```

## Source files

```text
raw/<mission>/<provider>/<provider_path>
raw/<mission>/<provider>/<provider_path>.sopran.json
```

`provider_path` is the file's path in the provider's archive; the source URL is the provider's base URL followed by this path.
For example, ARTEMIS P1 FGM is stored at `raw/artemis/nasa-spdf/themis/thb/l2/fgm/2011/thb_l2_fgm_20110701_v01.cdf`
and a NAIF generic kernel at `raw/spice/naif-generic-kernels/generic_kernels/lsk/naif0012.tls`.
`<mission>` is the mission name, or `spice` for generic SPICE kernels.

The sidecar JSON records:

| Key | Contents |
|---|---|
| `path` | Path relative to the Store root |
| `filename`, `mission`, `provider`, `provider_path`, `version` | Identification at the provider |
| `download_url`, `acquired_at` | Source URL and retrieval time (UTC) |
| `checksum`, `size_bytes` | sha256 and size in bytes |
| `migrated_without_manifest` | `true` when migration registered a file that had no sidecar |

### Migrating from earlier layouts

Earlier versions stored some source files elsewhere (`raw/artemis/themis/`, `raw/omni/omni2_YYYY.dat`, `raw/kaguya/pds3/`,
`raw/spice/kernels/`, and others). `sopran-store migrate-raw` finds each file's new location from a migration rule its mission
registered or from the sidecar's `mission`, `provider`, and `provider_path`, and moves the file and its sidecar
([Command Line](cli.md#sopran-store)). Dataset manifests that cite moved files, for example in `source_files`, are rewritten.
A file whose destination already exists is listed under `conflicts` instead of being overwritten, and files with neither a rule
nor a sidecar are listed under `unmanaged` and left in place. The changes are recorded in
`registry/raw-migration-<UTC time>.jsonl` (JSON Lines, appended before each change). Run `sopran-store revert-raw <journal>` to restore the previous layout. It checks each migrated file’s SHA-256 first and stops if its contents have changed.

## Datasets

```text
<layer>/<dataset ID with "." replaced by "/">/
  dataset.json        manifest
  schema.json         variables, dimensions, units, frames
  catalog.parquet     shard index (rebuildable from sidecars)
  shards/             Parquet shards, each with <shard>.sopran.json
  logs/               Pipeline run records <run_id>.json
  preview/            Pipeline quicklooks
  work/               files of runs in progress (machine-local)
```

Daily shards use Hive-style paths such as `shards/year=2008/month=01/day=01/part-000.parquet`.
Results under different conditions sit under the same dataset ID in `variants/<variant_id>/`, each with the layout above.

```text
features/kaguya/lmag/magnetic_connection/variants/sphere_1737.4_both/
```

### Manifest (`dataset.json`)

| Key | Contents |
|---|---|
| `dataset_id`, `layer`, `mission`, `instrument`, `product` | Dataset identification |
| `version` | Content version (default `"1"`) |
| `schema_version` | Schema version |
| `status` | `scratch`, `candidate` (default), `adopted`, `deprecated` |
| `managed` | Whether SOPRAN creates and reuses the dataset by itself; the default target of synchronization |
| `time_coverage` | Time range of the data |
| `source_files`, `source_datasets` | Input files inside the Store (root-relative paths) and input datasets |
| `external_source_files` | Input files outside the Store (such as local SPICE kernels). Only `name`, `checksum` (sha256), and `size_bytes` are recorded, never a path. Files that could not be read at write time have `null` `checksum` and `size_bytes`. Present only when there are external inputs |
| `provenance` | Pipeline stages, time range, download policy, run ID, analysis conditions (`context`), and so on |
| `parameters` | Settings used to create the data, such as processing history (`operations`) and alignment settings (`alignment`) |
| `partitioning` | How shards are split (for example `["year", "month", "day"]`) |
| `producer`, `software`, `created_at` | Producing process, SOPRAN and Python versions, creation time |

Absolute paths outside the Store that earlier versions wrote into `source_files` are still read. They are treated as external inputs,
and `store.verify_dataset()` checks only the source files inside the Store.

Parquet datasets record how schema dimensions map to table columns in `storage_layout`.

```json
{
  "storage_layout": {
    "format": "parquet",
    "layout": "long",
    "index_columns": ["time", "energy", "look"],
    "value_columns": ["counts"],
    "encoded_dims": []
  }
}
```

With `layout="array"`, only index columns such as `time` and array-valued columns are stored, and unexpanded dimensions are listed in `encoded_dims`.

### Catalog (`catalog.parquet`)

| Column | Contents |
|---|---|
| `path` | Shard path |
| `start`, `stop` | Time range of the shard |
| `row_count` | Number of rows |
| `checksum` | sha256 of the shard |
| `status` | `pending`, `running`, `complete`, `failed`, `skipped` |
| `schema_version` | Schema version |

Regular reads (`record.scan()`) read only `complete` shards.

## Sources of truth and indexes

`dataset.json`, `schema.json`, and the sidecar of each shard are the sources of truth. `catalog.parquet` and `registry/*.parquet`
are indexes rebuilt from them with `sopran-store rebuild`.

## Not synchronized

Machine-local files are never synchronized. `sopran-store excludes` prints the patterns.

```text
*.sopran-tmp*
*.sopran-bak*
/registry/
/cache/
work/
```
