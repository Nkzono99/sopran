"""Calibrated PDS4 GRS and NS observations in the original sampling order."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from sopran.core.config import DownloadMode
from sopran.core.errors import DecodeError
from sopran.core.pages import ProductDocumentation
from sopran.core.pds4 import Pds4Files, Pds4TableSource, read_pds4_array, read_pds4_table
from sopran.core.plan import LoadPlan
from sopran.core.schema import VariableSchema

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange

_NS_PRODUCT = re.compile(
    r"(?:epitherm|thermal|fast|moderated)_neutron_((?:high|low)(8|32)sec)\.xml"
)


def _acquisition_time(ert: np.ndarray) -> np.ndarray:
    # The PDS products use day-of-year from 1998 with fixed 2 s buffering
    # and 1.28 s travel corrections. The input retains its delivered precision.
    delta = pd.to_timedelta((ert.astype(float) - 1) * 86400 - 3.28, unit="s")
    return np.asarray((pd.Timestamp("1998-01-01") + delta).to_numpy(dtype="datetime64[ns]"))


def _sample_index(times: np.ndarray, time: TimeRange) -> np.ndarray:
    start = np.datetime64(time.start.replace(tzinfo=None), "ns")
    stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
    return np.flatnonzero((times >= start) & (times < stop))


class LpGammaRayData(Pds4TableSource, ProductDocumentation):
    title = "Lunar Prospector GRS"
    description = "Calibrated gamma-ray spectra with 32-second integrations."
    docs_path = "data/lunar-prospector/"
    example_code = 'spectra = spn.lunar_prospector.grs.load("1998_016_grs.xml")'

    def schema(self) -> VariableSchema:
        return VariableSchema(
            "Accepted Spectrum",
            ("record", "channel"),
            units="counts/(32 s)",
            time_scale="UTC",
            integration_seconds=32,
        )

    def plan(
        self,
        product: str | None = None,
        *,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        selected = time or self.default_time
        if product is None and selected:
            product = f"{selected.start:%Y_%j}_grs.xml"
        return LoadPlan(
            "lunar_prospector.grs",
            selected,
            self.planned(product, time=selected) if product else (),
            {"product": product},
            download or self.download,
            notes=() if product else ("Select a daily GRS label.",),
        )

    def load(
        self,
        product: str | None = None,
        *,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
        table: str | int = 0,
    ) -> xr.Dataset:
        if product is None:
            selected = time or self.default_time
            if selected is None:
                raise ValueError("Select a daily GRS label or supply its date.")
            product = f"{selected.start:%Y_%j}_grs.xml"
        return super().load(product, time=time, download=download, table=table)

    def read_product(
        self, path: Path | str, *, table: str | int = 0, time: TimeRange | None = None
    ) -> xr.Dataset:
        data = read_pds4_table(path, table=table)
        spectra = ("Accepted Spectrum", "Rejected Spectrum")
        data = data.rename_dims({data[name].dims[1]: "channel" for name in spectra})
        data = data.assign_coords(channel=np.arange(data.sizes["channel"]))
        for name in (*spectra, "Overload"):
            data[name].attrs["units"] = "counts/(32 s)"
        data["Deadtime"].attrs["units"] = "1"
        data["Earth_Received_Time"].attrs["units"] = "day of year from 1998"
        times = _acquisition_time(data["Earth_Received_Time"].values)
        data = data.assign_coords(time=("record", times, {"time_scale": "UTC"}))
        selected = time or self.default_time
        return data if selected is None else data.isel(record=_sample_index(times, selected))


@dataclass(frozen=True)
class LpNeutronData(Pds4Files, ProductDocumentation):
    """Join a calibrated neutron count product to the delivered position arrays."""

    title = "Lunar Prospector NS"
    description = "Calibrated neutron counts and co-registered spacecraft positions."
    docs_path = "data/lunar-prospector/"
    example_code = 'counts = spn.lunar_prospector.ns.load("epitherm_neutron_high32sec.xml")'

    time: TimeRange | None = None

    def schema(self) -> VariableSchema:
        return VariableSchema("Neutron_Counts", ("sample",), units="counts per integration")

    def plan(
        self,
        product: str = "epitherm_neutron_high32sec.xml",
        *,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        match = _NS_PRODUCT.fullmatch(product)
        if match is None:
            raise ValueError(f"Unknown neutron product: {product}")
        selected = time or self.time
        entries = self.planned(product, time=selected)
        if not product.startswith("moderated_"):
            entries += self.planned(f"position_{match[1]}.xml", time=selected, role="position")
        return LoadPlan(
            "lunar_prospector.ns",
            selected,
            entries,
            {"product": product},
            download or self.download,
        )

    def load(
        self,
        product: str = "epitherm_neutron_high32sec.xml",
        *,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
    ) -> xr.DataArray:
        match = _NS_PRODUCT.fullmatch(product)
        if match is None:
            raise ValueError(
                "Use a Lunar Prospector neutron product label, e.g. epitherm_neutron_high32sec.xml"
            )
        path = self.fetch(product, download=download)
        position = (
            path
            if product.startswith("moderated_")
            else self.fetch(f"position_{match[1]}.xml", download=download)
        )
        return self.read_product(path, position_label=position, time=time or self.time)

    def read_product(
        self,
        label: Path | str,
        *,
        position_label: Path | str | None = None,
        time: TimeRange | None = None,
    ) -> xr.DataArray:
        data = read_pds4_array(label, "Neutron_Counts").rename({"Neutron_Counts": "sample"})
        product = Path(label).name
        match = _NS_PRODUCT.fullmatch(product)
        if match is None:
            raise ValueError("The original NS label name identifies the sampling cadence")
        seconds = int(match[2])
        data.attrs.update(units=f"counts/({seconds} s)", integration_seconds=seconds)
        if position_label is not None:
            latitude = read_pds4_array(position_label, "Latitudes")
            longitude = read_pds4_array(position_label, "Longitudes")
            coords = {
                name: ("sample", array.values, {"units": "deg"})
                for name, array in (("lat", latitude), ("lon", longitude))
            }
            ert = None
            if seconds == 32:
                ert_name = (
                    "Earth_Received_times"
                    if match[1] == "low32sec" and not product.startswith("moderated_")
                    else "Earth_Received_Times"
                )
                ert = read_pds4_array(position_label, ert_name)
                altitude = read_pds4_array(position_label, "Spacecraft_Altitudes")
                coords["altitude"] = ("sample", altitude.values, {"units": "km"})
                coords["earth_received_time"] = (
                    "sample",
                    ert.values,
                    {"units": "day of year from 1998"},
                )
            try:
                data = data.assign_coords(coords)
            except ValueError as exc:
                raise DecodeError(
                    f"Neutron and position record counts differ: {label}, {position_label}"
                ) from exc
            files = latitude.attrs["source_files"]
            data.attrs["source_files"] = tuple(dict.fromkeys((*data.attrs["source_files"], *files)))
            if ert is not None:
                times = _acquisition_time(ert.values)
                data = data.assign_coords(time=("sample", times, {"time_scale": "UTC"}))
        if time is not None:
            if "time" not in data.coords:
                raise ValueError(
                    "NS time selection requires a 32-second product with its position file"
                )
            data = data.isel(sample=_sample_index(data.time.values, time))
        return data
