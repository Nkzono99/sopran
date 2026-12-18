# THEMIS

THEMIS A, D and E (THEMIS-A, THEMIS-D, THEMIS-E) are the probes that orbit in Earth's magnetosphere.
SOPRAN retrieves the daily Level 2 CDF files from NASA SPDF (CDAWeb) into the Store and reads FGM and ESA quantities and the Level 1 state position.
THEMIS-B and C fly around the Moon as ARTEMIS P1 and P2 and are read with `spn.artemis`.

## Entry points

- `a.fgm.magnetic_field`, `a.fgm.magnetic_field_gsm`: spin-resolution (~3 s) field vector (GSE, GSM, nT).
- `a.esa.ion_energy_flux`, `a.esa.electron_energy_flux`: differential energy flux.
  The energy is the per-record coordinate `energy` (`time, energy_bin`).
- `a.esa.ion_density`, `a.esa.ion_velocity` (GSE), `a.esa.electron_density`: ground-processed moments.
- `a.state.position`, `a.state.position_gsm`: Earth-centred spacecraft position (GSE, GSM, km).
- `d` and `e` have the same layout. ESA accepts `mode="reduced"` (default), `"full"`, or `"burst"`.

## Example

```python
import sopran as spn

th = spn.themis
time = spn.period("2008-02-26T03:00", "2008-02-26T06:00")

stack = spn.stack(
    th.a.esa.ion_energy_flux.spectrogram(time),
    th.a.fgm.magnetic_field_gsm.lines(time, components="xyz"),
)
plot_result = stack.plot()
```

`download=` (`missing`, `never`, `always`) sets the retrieval policy and `missing=` (`empty`, `warn`, `error`) the handling of days without a file.
See the THEMIS page of the public documentation for details.
