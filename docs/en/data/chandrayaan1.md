# Chandrayaan-1 SARA and M³

## M³ reflectance by wavelength

```python
import sopran as spn

strip = spn.chandrayaan1.m3.load("M3G20081118T222604", wavelength_nm=750)
strip.reflectance.isel(wavelength=0).plot.imshow()
```

The `[chandrayaan1]` extra reads NASA PDS Imaging Level 2 reflectance with the Level 1B locations for the same observation ID.
`wavelength_nm=` selects the nearest delivered band and retains its actual centre in nm. Omit it to read all bands.
`reflectance` is dimensionless, with per-pixel latitude, longitude and radius (m) in MOON_ME. The result keeps the original orbital strip grid.
The Level 1B `TIM.TAB` supplies UTC `time` for each image line. Use the `View` interval or `time=` to select lines.
Use `plan()` to see the archive directories. Even with `wavelength_nm=`, the source image is retrieved in full and stored under `raw/chandrayaan1/pds-imaging/`.
To select matching versions from local files, pass the RFL, LOC and TIM files directly to `read_product()`.

[NASA PDS M³ Level 2](https://pds.nasa.gov/ds-view/pds/viewDataset.jsp?dsid=CH1-ORB-L-M3-4-L2-REFLECTANCE-V1.0)

## SARA EDRs

`spn.chandrayaan1.sara` reads Experiment Data Records (EDRs) for ions from SWIM and neutral atoms from CENA.
Install `sopran[chandrayaan1]` to include the reading dependencies.

```python
import sopran as spn

time = spn.period("2009-03-09T04:34:48", "2009-03-09T04:34:50")
swim = spn.view(time=time).chandrayaan1.sara.swim
products = swim.load()
counts = products[0].accumulation_counts.to_xarray()
```

`load()` returns a `SaraObservation` for each source product. UTC timestamps mark the measurement start. Each observation retains the orbit number, integration cycle count, and available spacecraft subpoint, altitude, and compression mode.
The two digits in the quality code report data quality and timing quality, respectively. Timing value 3 means there are no known UTC timing issues.

| Variable | Dimensions | Contents |
|---|---|---|
| `accumulation_counts` | `time, accumulation_bin` | EDR accumulation matrix |
| `scaling_counts` | `time, scaling_bin` | EDR scaling matrix |

The matrices retain the published values in their original column order. `pds_axis_names` and `pds_axis_lengths` expose the label's axis names and lengths.
CENA counter-mode products have no scaling matrix, so `scaling_bin` has length zero.
Flux calibration and decompression are planned.

SOPRAN selects products by time through ESA PSA EPN-TAP and saves the ZIPs with PDS3 labels and ASCII tables under `raw/chandrayaan1/esa-psa/`.
Use `swim.read_product(path)` to read a ZIP already on disk.
Set `include_questionable=True` to include products in the archive's `QUESTIONABLE` directory.
[ESA SWIM](https://doi.org/10.5270/esa-f282cwo) · [ESA CENA](https://doi.org/10.5270/esa-1i7js7s)
