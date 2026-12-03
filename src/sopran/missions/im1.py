"""Calibrated IM-1 ROLSES spectra, preserving each receiver's native axes."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.cdf import cdf_epoch, cdf_raw, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DatasetNotFoundError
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
_PSD = VariableSchema("power_spectral_density", _DIMS, "mV^2/(m^2 Hz)", log_scale=True)
_VOLTAGE = VariableSchema("voltage", _DIMS, "mV")
ROLSES_SCHEMA = InstrumentSchema("im1", "rolses", (_PSD, _VOLTAGE))


class Rolses:
    def __init__(self, files: ArchiveFiles, download: DownloadMode, time: TimeRange | None) -> None:
        self.files = files
        self.download = download
        self.time = time

    def schema(self) -> InstrumentSchema:
        return ROLSES_SCHEMA

    def plan(self, *, phase: Phase = "surface") -> str:
        return _BASE + self._path(phase)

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
    ) -> SopranArray:
        """Read one DSP input and band with a frequency coordinate in kHz."""

        import xarray as xr

        if antenna not in ("A", "B", "C", "D") or band not in ("low", "high"):
            raise ValueError("Choose DSP input A, B, C or D and band 'low' or 'high'")
        schema = self.schema().variable(quantity)
        relative = self._path(phase)
        policy = self.download if download is None else resolve_download_mode(download)
        label = self.files.fetch(
            str(Path(relative).with_suffix(".lblx").as_posix()), download=policy
        )
        path = self.files.fetch(relative, download=policy)
        if path is None:
            raise DatasetNotFoundError(self.plan(phase=phase))
        source_files = (path,) if label is None else (label, path)
        cdf = open_cdf(path, extra="im1")
        name = f"{antenna}{band[0].upper()}_{'PSD' if schema == _PSD else 'VOLTS'}"
        attrs = cdf.varattsget(name)
        frequency = cdf_raw(cdf, attrs["DEPEND_1"]).reshape(-1)
        times = cdf_epoch(cdf, attrs["DEPEND_0"])
        values = cdf_values(cdf, name, rows=times.size).reshape(-1, frequency.size)
        antenna_status = cdf_raw(cdf, f"{antenna}_antenna_status").item()
        selected = (
            time
            or self.time
            or day(f"{_PRODUCTS[phase][:4]}-{_PRODUCTS[phase][4:6]}-{_PRODUCTS[phase][6:8]}")
        )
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
        return SopranArray(schema.name, selected, schema, source_files, xr=data)


class Im1:
    """Intuitive Machines IM-1 Nova-C lander."""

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
