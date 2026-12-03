# Experimental APIs

This namespace contains reusable research code, not supported instrument APIs.
Import the specific model or adapter explicitly. Importing `sopran` or
`sopran.experimental` does not load these implementations.

## Inventory

| Modules | Status and open questions | Promotion requirements |
|---|---|---|
| `electron_reflection.finite_bin` | Folded finite-bin bottom/scale model with optional energy-dependent bottom, beta-binomial count likelihood (Huber for flux-only input), optional D_out, loss-cone test and Rm profile | Recovery against an independent forward model (e.g. test-particle tracing) and independent field validation; convergence is separate from identification |
| `electron_reflection.halekas` | Fixed-backscatter hard/probit distribution comparison | Defined uncertainty limits and representative independent comparisons |
| `electron_reflection.common` | Shared paired-count input, exposure validation and boundary convention | Preserve input units, masks, zero/missing distinctions |
| `kaguya.er_batch` | Day-sharded full-period fits, frozen run identity, Slurm-ready CLI | Pilot agreement on the target cluster and a completed full-period run |
| `kaguya.er` | Shared ESA/LMAG/SPICE input preparation and explicit estimator calls | Calibration, pairing, exposure, geometry and reader regression tests |
| `electron_reflection.maps` | Bin-overlap redistribution of native pitch records onto a common grid, affected/reference fold, `fit_valid` | Stated redistribution assumption checked against an independent rebinning; grid choice documented per use |
| `kaguya.er_windows` | Native-record union, record geometry, 16 s calendar windows and their coverage/geometry/mode records | Window rules reviewed with the ER method; reproduces the 2026-09 mission run (checked per day against its export) |
| `moon.connection` | `svm3d_native_connection_v1` connection screening on SVM3D traces | Same as `moon.svm3d`, plus a connection definition independent of the uniform-residual assumption |
| `waves`, `kaguya.waves` | Candidate detectors, ridge tracking, clustering and presets | Frozen feature/quality contracts, calibrated labels and instrument comparisons |
| `moon.svm3d` | Tsunakawa SVM3D shell grid, native RK4 tracing through a uniform external field, interpolation accuracy report | Documented grid build and accuracy limits; a field-line connection contract that is independent of ER |
| `kaguya.dht` | dHT boost (OMNI aberration restored, Moon and spacecraft motion, HT in the Moon frame) and shifted-frame pitch spectra; coverage drops to about a quarter of records | Agreement with the 2026-09 lunarsat 20-minute validation on real data; a decision on which ER products use the dHT branch |
| `kaguya.spacecraft_potential`, `kaguya.pace_lowlevel` | ESA edge and ion-peak potential proxies with direct/smoothed/prior gap filling (diagnostic quality); record-level PBF1 tables | Independent potential comparison; ion proxies stay diagnostic until the -57 V offset is explained |
| `electron_reflection.mirror_transmission` | Ported robust mirror-transmission comparison estimator (shared boundary, per-energy nuisance, soft-L1) | Comparison role only; retire when finite-bin profiles cover the same question |
| `moon.test_particle`, `moon.closure` | Boris orbits in SVM3D plus uniform field; closed-island labelling | Forward-model recovery of a loss cone against finite-bin; thresholds for closure tied to a documented product |
| `kaguya.field_residual`, `statistics.ridge` | Residual decomposition, quiet baseline, standardized ridge with track-grouped CV and external gain | Feature contracts for the environment-response study and a saved product definition |

ER inventory reviewed: 2026-10-02; finite-bin count likelihood added 2026-10-10; lunarsat ports (dHT, potential, residual, test particle, mirror transmission) added 2026-10-13. Finite-bin and Halekas are the retained
estimators. Paired-count, binary, joint, global-joint and incident models,
their dedicated research helpers and the former standalone JSONL CLI are retired.
See `docs/ja/experimental/er.md` (English: `docs/en/experimental/er.md`).
Historical runners, source snapshots and saved products stay under `working/`.
No ER fit or wave candidate is promoted by this cleanup.

## Rules

- Dependencies point from experiments to standard APIs, never the reverse.
- Optional model dependencies belong in the `experimental` extra. Use mission
  and plotting extras separately.
- Keep typed inputs, units, missing/zero semantics and focused regressions.
- ER results are returned without automatic Store writes. Save settings and
  provenance with each result; do not reuse another model's stored product.
- Native kernels are private implementation details in `sopran._native`.
- Put runs, large outputs, research reports and surveys under `working/`.
- Before release, decide whether to promote, retain or remove each experiment.
  Promotion requires documentation and tests; numerical agreement alone
  does not imply physical accuracy.
- Removed experimental imports have no compatibility aliases or fallback.

Usage: `docs/ja/experimental/` and `docs/en/experimental/`.
