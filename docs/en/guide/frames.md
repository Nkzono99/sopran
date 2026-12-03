# Coordinate Frames

Vector quantities (magnetic field, position) carry their frame in the schema. For example, LMAG `magnetic_field` is in `MOON_ME`
and `magnetic_field_gse` in `GSE`. Transforms to other frames are explicit with `transform()`, and the conditions used,
such as SPICE kernels, are collected in a `FrameContext` and kept as provenance.

## Transform

```python
# pass kernels (here a meta-kernel) that define both the source and target frames
frames = spn.FrameContext(spice_kernels=("kernels/kaguya.tm",))

b = spn.kaguya.lmag.magnetic_field.load(time)        # MOON_ME
b_sc = b.transform("SELENE_M_SPACECRAFT", context=frames)
b_sc.metadata["operations"]                           # record of source, target, backend, and kernels
```

Arrays of three-component vectors with times can be transformed directly.

```python
frames.transform_vectors(
    [[1.0, 0.0, 0.0]],
    times=["2008-01-01T00:00:00"],
    source_frame="MOON_ME",
    target_frame="SELENE_M_SPACECRAFT",
)
```

From a `View`, `view.frame_context()` uses the SPICE kernels, time scale, and backend set on the view.

## Transform rules

- A transform to the same frame is recorded as an identity transform.
- Transforms between different frames currently use `spiceypy` (SPICE). Pass a leap-second kernel and the frame kernels and
  ephemerides that define both frames in `spice_kernels`. If something is missing, SOPRAN stops with `FrameTransformError` instead of guessing.
  `SSE` and `GSE` are not in NAIF's generic kernels. SOPRAN defines them in a bundled frame kernel (`sopran/frames/sopran_frames.tf`)
  and loads it automatically when a transform involves them. As in the THEMIS/ARTEMIS SPEDAS routines (`gse2sse.pro`, `sse2sel.pro`),
  `SSE` has X from the Moon to the Sun, Y as the ecliptic north pole (ecliptic of date) crossed with X, and Z = X × Y.
  Because the Moon leaves the ecliptic plane, Z differs slightly from ecliptic north. `GSE` has X from the Earth to the Sun and Z aligned with ecliptic north.
- Directional quantities such as magnetic field and velocity are only rotated to the new axes.
- Arrays with length units (`km`, `m`) are treated as positions. When the target frame has a different origin, the origin moves too.
  SOPRAN treats positions in `GSE`, `GSM`, and `SM` as Earth-centred and positions in `SSE`, `SEL`, `MOON_ME`, `MOON_PA`, and `IAU_MOON` as Moon-centred.
  For example, `GSE` to `SSE` rotates the axes and subtracts the Moon's position seen from the Earth, so it also needs a planetary ephemeris kernel such as DE421.
  The new origin is recorded in the array's `attrs["origin"]` and in the `frame_transform` record.
  To transform positions from a frame without its own origin, such as `J2000`, into an Earth- or Moon-centred frame, set `attrs["origin"]` (`"EARTH"`, `"MOON"`, ...).
  Without it, SOPRAN raises `FrameTransformError` instead of guessing.
- Times are read in the `time_scale` (`utc`, `tdb`, or `tt`; `et` is an alias of `tdb` and `tdt` of `tt`). The default is `utc`;
  other values raise `ConfigError`.
- Transforms among `GSE`, `GSM`, and `SM` are planned to use `spacepy` and are not implemented.
  `frames.plan("GSE", "GSM")` reports `status` `"planned"`, and attempting the transform raises `FrameTransformError`.

`frames.plan(source, target)` returns the selected backend and status without running anything.

| Status | Meaning |
|---|---|
| `applied` | Same frame (identity) |
| `implemented` | Both frames are defined by SPICE itself, NAIF's generic kernels, or SOPRAN's frame kernel |
| `needs_kernel_frame` | A frame defined only by mission kernels, such as a spacecraft frame; pass those kernels in `spice_kernels` |
| `planned` | Planned (among `GSE`, `GSM`, and `SM`) |
| `unavailable` | A label without a single definition (`SEL`, `Moon body-fixed`); relabel the data with its defining frame first |

`frames.metadata()` separates the backends installed in the environment (`available_backends`) from those SOPRAN treats as implemented (`implemented_backends`).

You normally do not choose a backend. Fix one only when the research requires it, with `FrameContext(default_backend="spiceypy")`
or `project.view(..., backend={"frames": "spiceypy"})`.

## Getting SPICE kernels

`spn.frames.moon_spice_kernels()` returns the NAIF generic kernels needed among the lunar frames (`MOON_ME`, `MOON_PA`), `SSE`,
and `GSE` (leap seconds, lunar frames and orientation, DE421). They are stored in the Store's
`raw/spice/naif-generic-kernels/generic_kernels/` and kernels already present are not retrieved again.

```python
frames = spn.FrameContext(spice_kernels=spn.frames.moon_spice_kernels())
art = spn.artemis.p1.state.position.load(time)          # SSE (Moon-centred)
art_me = art.transform("MOON_ME", context=frames)
```

KAGUYA `orbit.sza` uses the same kernels when none are given.
Kernels including KAGUYA attitude are available from `sopran.missions.kaguya.selene_spice_kernels(store, time)`.

## Common frames

| Name | Meaning |
|---|---|
| `MOON_ME` | Moon-fixed Mean Earth/Polar Axis frame |
| `MOON_PA` | Moon-fixed Principal Axis frame |
| `SSE` | Moon-centered Selenocentric Solar Ecliptic frame |
| `GSE` | Earth-centered Geocentric Solar Ecliptic frame |
| `GSM` | Earth-centered Geocentric Solar Magnetospheric frame |
| `SELENE_M_SPACECRAFT` | KAGUYA (SELENE) spacecraft frame; the reference for PACE viewing directions |
