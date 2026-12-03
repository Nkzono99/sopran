# Configuration

The main things to configure are where data is stored (the Store) and the download policy.
Settings come from the session, the user config file, environment variables, and the Project `sopran.toml`; explicit arguments always win.

## Choose a storage location first

With nothing configured, `spn.kaguya`, `spn.Kaguya()`, and `spn.Store()` all use `sopran_data/` under the Project root.
Without a `sopran.toml`, the Project root is the current directory, so each working directory would get its own Store.
Set the storage location first with one of these:

| Method | Scope | How |
|---|---|---|
| Session setting | The running Python process | `spn.config.use(store="/path/to/sopran_data")` |
| User config file | Every process of that user | `spn.config.save_user(store="/path/to/sopran_data")` |
| Environment variable | Processes that inherit it | `SOPRAN_DATA_ROOT=/path/to/sopran_data` |
| Project `sopran.toml` | Inside that Project | `[store] data_root = "data"` |

## Session settings

```python
import sopran as spn

spn.config.use(store="/path/to/sopran_data", download="never")

with spn.config.using(store="/path/to/other_data"):
    spn.kaguya.esa1.counts.load(time)     # another Store only inside this block

spn.config.reset()                        # clear the session settings
```

`use` and `using` accept `store` (or `data_root` and `cache_root`), `shared_raw_root`, `project`, `artifact_root`, `download`,
`frame`, `cache`, and `backends`. They never modify config files.

`spn.Store("/path")` only creates a Store object; it does not change the Store used by `spn.kaguya`.
Use `spn.config.use(store=...)` to change it for the short entry points.

## User config file

`spn.config.save_user(...)` saves the same arguments to the user config file. You can also edit the file directly.

| OS | Location |
|---|---|
| Windows | `%APPDATA%\sopran\config.toml` |
| macOS | `~/Library/Application Support/sopran/config.toml` |
| Linux | `$XDG_CONFIG_HOME/sopran/config.toml` (or `~/.config/sopran/config.toml`) |

`SOPRAN_CONFIG` selects a specific file. If the file above does not exist and the legacy
`~/.sopran/config.toml` does, the legacy file is read. Relative paths resolve against the config file's directory.

```toml
[store]
data_root = "/path/to/sopran_data"
cache_root = "/path/to/sopran_cache"   # defaults to <data_root>/cache

[defaults]
download = "missing"
frame = "SSE"
cache = true

[backends]
frames = "spiceypy"
plot = "matplotlib"

[project]
root = "/path/to/default_project"       # default Project for the short entry points
artifact_root = "artifacts"
```

## Project `sopran.toml`

`spn.view(...)` and the short entry points such as `spn.kaguya` use the first `sopran.toml` found from the current directory upward
as the Project settings. Relative paths resolve against the Project directory.

```toml
[project]
artifact_root = "artifacts"

[store]
data_root = "data"
cache_root = "cache"

[defaults]
frame = "SSE"
download = "never"

[defaults.region]
body = "moon"
lon = [350, 10]
lat = [-5, 5]
lon_domain = "0_360"

[backends]
frames = "spiceypy"

[cases.example]
start = "2008-02-01T00:00:00"
stop = "2008-02-02T00:00:00"
```

The `[cases.*]` format is described in [Time, Regions, And Cases](views-cases.md#case).

## Shared laboratory storage

Mount the shared storage as a filesystem and point SOPRAN at the shared Store's `raw/` directory.
If the mount point varies across users, set the path in the user config file or an environment variable.

```toml
[store]
data_root = "/path/to/my/sopran_data"
shared_raw_root = "/mnt/lab/sopran/raw"
```

On Windows, a UNC path such as `shared_raw_root = '\\lab-nas\sopran\raw'` also works.
From Python, use `spn.config.use(shared_raw_root=...)` or `spn.Store(..., shared_raw_root=...)`.

SOPRAN looks for each source file in the local Store, then the shared directory, then the provider.
Shared files are copied to the same relative path in the local Store. Once copied, files remain available when the share is down.
Results and caches use the local Store settings.
An administrator or user populates the share. See [Sharing raw files](store-sync.md#sharing-raw-files).

## Environment variables

| Variable | Role |
|---|---|
| `SOPRAN_CONFIG` | Path of the user config file |
| `SOPRAN_DATA_ROOT` | Store root |
| `SOPRAN_CACHE_ROOT` | Cache root; defaults to `<Store root>/cache` |
| `SOPRAN_SHARED_RAW_ROOT` | `raw/` directory of the shared Store |
| `SOPRAN_ARTIFACT_ROOT` | Where `project.save()` writes |
| `SOPRAN_DOWNLOAD_MODE` | Default download policy |
| `SOPRAN_OFFLINE` | When `1`, `true`, `yes`, or `on`, the default download policy becomes `never` |

## Download policy

| Value | Behavior |
|---|---|
| `missing` (default) | Retrieve files from the provider if absent from both the local Store and the share |
| `never` | Use the local Store and configured share without contacting providers. Missing files raise or give empty results, depending on `missing=` |
| `always` | Retrieve again from the provider |

Set it on mission objects (`spn.Kaguya(download=...)`), on a `View`, or per call (`load(download=...)`).
On machines without outbound network access, such as supercomputer compute nodes, set `SOPRAN_OFFLINE=1`.
Environment variables outrank config files (`sopran.toml`, user config), so SOPRAN skips provider access even when a file says
`download = "missing"`. Values set in code (arguments, `spn.config.use`) outrank environment variables.

## Precedence

Earlier entries win.

| Setting | Precedence |
|---|---|
| Store root | argument (`Store(root)`, `store=`) > session > `SOPRAN_DATA_ROOT` > Project `[store]` > user `[store]` > `<Project root>/sopran_data` |
| Cache root | `cache_root` and `SOPRAN_CACHE_ROOT` in the same order as above, otherwise `<Store root>/cache` |
| Shared raw root | `shared_raw_root` and `SOPRAN_SHARED_RAW_ROOT` in the same order as above. Without a share, the local Store is used on its own |
| Project root (short entry points, `spn.view`, `spn.Store()`) | session `project=` > first `sopran.toml` found upward > user `[project].root` > current directory |
| Artifact root | argument > session > `SOPRAN_ARTIFACT_ROOT` > Project `[project]` > user `[project]` > Project root |
| Download | argument (`load`, mission, `View`) > session > `SOPRAN_OFFLINE` > `SOPRAN_DOWNLOAD_MODE` > Case value > Project `[defaults]` > user `[defaults]` > `missing` |
| `frame`, `time_scale`, `quality` | argument > Case value > session > Project `[defaults]` > user `[defaults]` |
| `cache` | argument > session > Case value > Project `[defaults]` > user `[defaults]` |
| Backends | argument > session > Case value > Project `[backends]` > user `[backends]` > automatic |
| Case region | `[cases.<name>.region]` > `[defaults.region]` |

Analysis conditions (`frame`, `time_scale`, `quality`, the region) are part of a Case's definition, so the Case value outranks the session.
Execution policy (download, `cache`, backends) depends on the machine and the run, so the session and environment variables outrank the Case value.

The Store root and the download policy resolve in the same order whether you use a short entry point such as `spn.kaguya`,
an explicit object such as `spn.Kaguya()`, `spn.Store()`, or a `View` or `Case`.

You normally do not set backends. Coordinate transforms choose one from the source and target frames
([Coordinate Frames](frames.md)).

Invalid values, such as an unknown download policy or a key that should be a table, raise `ConfigError`.
