# LADEE and Lunar Lander Observations

Read LADEE orbital observations, Apollo surface plasma, IM-1 radio spectra and Chandrayaan-3 Langmuir probe tables.
Install `[pds]` for PDS4 tables and `[im1]` for ROLSES.

## LADEE impacts and spectra

```python
import sopran as spn

impacts = spn.ladee.ldex.load("mass_13297_13304.xml")
mass_scan = spn.ladee.nms.load("2014-03/nms_cal_sci_37071_20140331_232205.xml")
uv = spn.ladee.uvs.load("0011L/UVS_CAL_0011l_0000.XML")
```

| Entry point | Table axis | Main variables |
|---|---|---|
| `ladee.ldex` | `time` (UTC impact time) | `MASS` (kg), `MCP_CHARGE` (C), `QUALITY`, `SATURATED` |
| `ladee.nms` | `record` (one scan record per integration) | `Time` (SCLK seconds), `Integration_Period` (s), `Mass` (u/e), `Counts_Per_Second` (Hz) |
| `ladee.uvs` | `wavelength` (nm) | `Flux` (W/(nm m² sr)). The label supplies the observation start and stop in UTC |

Select observations by the label path relative to the archive collection. Labels and tables go under `raw/ladee/pds-atmospheres/` in the Store.
Converting NMS SCLK to UTC and attaching observation geometry requires SPICE. UVS attaches wavelengths to the native spectral pixels from the archived wavelength calibration table.
An interval crops LDEX by impact time. NMS and UVS verify overlap with the label's observation interval and return the entire selected product.

[NASA PDS LADEE archive](https://pdsatmospheres.nmsu.edu/data_and_services/atmospheres_data/LADEE/mainr.html)

## Apollo SWS and CPLEE

```python
(sws,) = spn.apollo.sws.load(spn.period("1971-11-10T00:00", "1971-11-10T00:02"))
(cplee,) = spn.apollo.cplee.load(spn.period("1973-01-01T17:44", "1973-01-01T17:45"))
```

The readers return one `xarray.Dataset` per day, with `time` cropped to the selected UTC interval. `site_latitude` and `site_longitude` give the LROC coordinates of the ALSEP central station.
The Apollo 12 SWS 28-second table contains `DENSITY` (protons/cm³), `VEL` (km/s), `VTH` (km/s) and `FLAG`.
Apollo 14 CPLEE reports differential electron and ion fluxes (1/(cm² s sr eV)) for analyzers A and B and the original `mode_step`. Channel centres in eV are available as `energy_ea`, `energy_eb`, `energy_pa` and `energy_pb` from the accompanying support table.

[NASA PDS Apollo archive](https://pds-geosciences.wustl.edu/missions/apollo/) · [LROC ALSEP coordinates](https://lroc.im-ldi.com/images/938)

## IM-1 ROLSES

```python
spectrum = spn.im1.rolses.load(phase="surface", antenna="A", band="low")
spn.stack(spectrum.spectrogram(y="frequency")).plot()
```

Spectra have `time` (UTC) and `frequency` (kHz) axes. The default quantity is power spectral density (mV²/(m² Hz)). Use `quantity="voltage"` for voltage in mV.
`phase="surface"` selects the 27 February 2024 product. Choose `"surface_checkout"` for 26 February, `"orbit"` for lunar orbit or `"ground"` for integration testing.
`antenna` takes the PDS DSP input (A through D). The `antenna_status` coordinate is `0` for stowed and `1` for deployed.

[NASA PDS ROLSES calibrated spectra](https://pds.nasa.gov/ds-view/pds/viewCollection.jsp?identifier=urn:nasa:pds:clps_to2_im_rolses:data_cal_efl_spectra)

## Chandrayaan-3 RAMBHA-LP

Keep the XML label beside the data downloaded from PRADAN and call `spn.chandrayaan3.rambha_lp.read_product(label)`.
The `xarray.Dataset` carries the original variable names, units and measurements. Pass the label's UTC column name as `utc_field` to apply the `View` or `time=` interval.
This entry point reads PDS4 tables. Density derivation from sweeps and testing with a PRADAN product remain pending.

[ISRO data release](https://www.isro.gov.in/Release_of_Chandrayaan-3_science_data_to_the_Scientific_Community.html) · [PRADAN](https://pradan.issdc.gov.in/ch3/) · [LROC landing site](https://lroc.im-ldi.com/images/1314)
