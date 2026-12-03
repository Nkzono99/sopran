"""Calibrated IM-1 ROLSES spectra, preserving each receiver's native axes."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.availability import Availability, MissingMode, MissingUnit, validate_missing_mode
from sopran.core.cdf import cdf_epoch, cdf_raw, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.pages import ProductDocumentation
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.sources import register_source
from sopran.core.store import Store
from sopran.core.time import TimeRange, day

if TYPE_CHECKING:
    from sopran.core.view import View

_BASE = "https://pds-ppi.igpp.ucla.edu/data/clps_to2_im_rolses/"
Phase = Literal["surface", "surface_checkout", "orbit", "ground"]
_PRODUCTS: dict[Phase, str] = {
    "ground": "20231207201036",
    "orbit": "20240221031746",
    "surface_checkout": "20240226171335",
    "surface": "20240227053956",
}
_DIMS = ("time", "frequency")
_PSD = VariableSchema(
    "power_spectral_density", _DIMS, "mV^2/(m^2 Hz)", log_scale=True, time_scale="UTC"
)
_VOLTAGE = VariableSchema("voltage", _DIMS, "mV", time_scale="UTC")
ROLSES_SCHEMA = InstrumentSchema("im1", "rolses", (_PSD, _VOLTAGE))


class Rolses(ProductDocumentation):
    title = "IM-1 ROLSES"
    docs_path = "data/lunar-observations/"
    description = "Calibrated antenna spectra in native low and high receiver bands."
    example_code = 'spectra = spn.im1.rolses.load(phase="surface", antenna="A", band="low")'

    def __init__(self, files: ArchiveFiles, download: DownloadMode, time: TimeRange | None) -> None:
        self.files = files
        self.download = download
        self.time = time

    def schema(self) -> InstrumentSchema:
        return ROLSES_SCHEMA

    def plan(
        self,
        time: TimeRange | None = None,
        *,
        phase: Phase = "surface",
        antenna: Literal["A", "B", "C", "D"] = "A",
        band: Literal["low", "high"] = "low",
        quantity: Literal["power_spectral_density", "voltage"] = "power_spectral_density",
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        if antenna not in ("A", "B", "C", "D") or band not in ("low", "high"):
            raise ValueError("Choose DSP input A, B, C or D and band 'low' or 'high'")
        self.schema().variable(quantity)
        relative = self._path(phase)
        date = _PRODUCTS[phase][:8]
        selected = time or self.time or day(f"{date[:4]}-{date[4:6]}-{date[6:]}")
        return LoadPlan(
            "im1.rolses",
            selected,
            (
                self.files.planned(Path(relative).with_suffix(".lblx").as_posix(), role="label"),
                self.files.planned(relative, time=selected),
            ),
            {"phase": phase, "antenna": antenna, "band": band, "quantity": quantity},
            self.download if download is None else resolve_download_mode(download),
        )

    def _path(self, phase: Phase) -> str:
        if phase not in _PRODUCTS:
            raise ValueError(f"Unknown ROLSES phase {phase!r}; choose from {tuple(_PRODUCTS)}")
        return f"data_cal_spectra/im-1_rolses_l2_efl_spectra_{_PRODUCTS[phase]}_v01.cdf"

    def load(
        self,
        time: TimeRange | None = None,
        *,
        phase: Phase = "surface",
        antenna: Literal["A", "B", "C", "D"] = "A",
        band: Literal["low", "high"] = "low",
        quantity: Literal["power_spectral_density", "voltage"] = "power_spectral_density",
        download: DownloadMode | None = None,
        missing: MissingMode = "error",
    ) -> SopranArray:
        """Read one DSP input and band with a frequency coordinate in kHz."""

        import xarray as xr

        if antenna not in ("A", "B", "C", "D") or band not in ("low", "high"):
            raise ValueError("Choose DSP input A, B, C or D and band 'low' or 'high'")
        validate_missing_mode(missing)
        schema = self.schema().variable(quantity)
        relative = self._path(phase)
        policy = self.download if download is None else resolve_download_mode(download)
        label = self.files.fetch(
            str(Path(relative).with_suffix(".lblx").as_posix()), download=policy
        )
        path = self.files.fetch(relative, download=policy)
        plan = self.plan(time, phase=phase, antenna=antenna, band=band, quantity=quantity)
        assert plan.time is not None
        selected = plan.time
        if path is None:
            unit = MissingUnit(
                selected, "not_downloaded" if policy == "never" else "not_in_archive", relative
            )
            availability = Availability(selected, (unit,))
            availability.report(missing, label=plan.dataset_id)
            empty = xr.DataArray(
                np.empty((0, 0)),
                dims=_DIMS,
                name=schema.name,
                coords={
                    "time": np.empty(0, dtype="datetime64[ns]"),
                    "frequency": ("frequency", [], {"units": "kHz"}),
                },
                attrs={"units": schema.units, "time_scale": "UTC"},
            )
            return SopranArray(schema.name, selected, schema, xr=empty, availability=availability)
        source_files = (path,) if label is None else (label, path)
        cdf = open_cdf(path, extra="im1")
        name = f"{antenna}{band[0].upper()}_{'PSD' if schema == _PSD else 'VOLTS'}"
        attrs = cdf.varattsget(name)
        frequency = cdf_raw(cdf, attrs["DEPEND_1"]).reshape(-1)
        times = cdf_epoch(cdf, attrs["DEPEND_0"])
        values = cdf_values(cdf, name, rows=times.size).reshape(-1, frequency.size)
        antenna_status = cdf_raw(cdf, f"{antenna}_antenna_status").item()
        start = np.datetime64(selected.start.replace(tzinfo=None), "ns")
        stop = np.datetime64(selected.stop.replace(tzinfo=None), "ns")
        keep = (times >= start) & (times < stop)
        data = xr.DataArray(
            values[keep],
            name=schema.name,
            dims=_DIMS,
            coords={
                "time": times[keep],
                "frequency": ("frequency", frequency, {"units": "kHz"}),
                "antenna_status": ((), antenna_status, {"description": "0 stowed, 1 deployed"}),
            },
            attrs={
                "units": schema.units,
                "phase": phase,
                "dsp_input": antenna,
                "band": band,
                "time_scale": "UTC",
                "source_variable": name,
            },
        )
        availability = Availability(
            selected, () if keep.any() else (MissingUnit(selected, "no_records", relative),)
        )
        availability.report(missing, label=plan.dataset_id)
        return SopranArray(
            schema.name, selected, schema, source_files, xr=data, availability=availability
        )


class Im1(ProductDocumentation):
    """Intuitive Machines IM-1 Nova-C lander."""

    title = "IM-1"
    docs_path = Rolses.docs_path
    example_code = Rolses.example_code
    description = "Nova-C lander and the ROLSES radio receiver."

    def endpoints(self) -> dict[str, Rolses]:
        return {"rolses": self.rolses}

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.rolses = Rolses(
            ArchiveFiles(store or Store(), "im1", "pds-ppi", _BASE),
            resolve_download_mode(download),
            time,
        )

    @classmethod
    def from_view(cls, view: View) -> Im1:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )


register_source("im1", "sopran.missions.im1:Im1.from_view")
