"""Wind SWE key parameters and MFI one-minute magnetic field from NASA SPDF."""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import (
    ArchiveFiles,
    list_archive_files,
    newest_local_version,
    newest_version,
)
from sopran.core.cdf import cdf_epoch, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/wind/"
_XYZ = ("time", "component")
_DENSITY = VariableSchema("proton_density", ("time",), "cm^-3", description="SWE proton density.")
_VELOCITY = VariableSchema(
    "velocity", _XYZ, "km/s", frame="GSE", description="SWE solar wind velocity."
)
_THERMAL_SPEED = VariableSchema(
    "thermal_speed", ("time",), "km/s", description="SWE most probable proton thermal speed."
)
_FIELD = VariableSchema(
    "magnetic_field", _XYZ, "nT", frame="GSE", description="MFI one-minute mean magnetic field."
)
WIND_SWE_SCHEMA = InstrumentSchema("wind", "swe", (_DENSITY, _VELOCITY, _THERMAL_SPEED))
WIND_MFI_SCHEMA = InstrumentSchema("wind", "mfi", (_FIELD,))


@dataclass(frozen=True)
class WindLoadPlan:
    dataset_id: str
    time: TimeRange
    remote_directories: tuple[str, ...]


@dataclass(frozen=True)
class WindVariable:
    mission: Wind
    schema_definition: VariableSchema
    dataset: Literal["wi_k0_swe", "wi_h0_mfi"]
    cdf_name: str
    quality_name: str | None = None

    def schema(self) -> VariableSchema:
        return self.schema_definition

    def _directory(self, year: str) -> str:
        return f"swe/swe_k0/{year}" if self.dataset == "wi_k0_swe" else f"mfi/mfi_h0/{year}"

    def plan(self, time: TimeRange | None = None) -> WindLoadPlan:
        selected = time if time is not None else self.mission.time
        if selected is None:
            raise ValueError("Wind requires a TimeRange or a View with a time selection")
        return WindLoadPlan(
            self.dataset.upper(),
            selected,
            tuple(
                _BASE + self._directory(year) + "/"
                for year in sorted({d[:4] for d in selected.days()})
            ),
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: Literal["empty", "warn", "error"] = "empty",
    ) -> SopranArray:
        """Return native UTC records and any corresponding provider quality flags."""

        import xarray as xr

        selected = self.plan(time).time
        if missing not in {"empty", "warn", "error"}:
            raise ValueError("missing must be 'empty', 'warn', or 'error'")
        policy = self.mission.download if download is None else resolve_download_mode(download)
        files = self.mission.files
        paths: list[Path] = []
        arrays: list[xr.DataArray] = []
        listings: dict[str, tuple[str, ...]] = {}
        absent: list[str] = []
        for day in selected.days():
            directory = self._directory(day[:4])
            pattern = re.compile(rf"{self.dataset}_{day.replace('-', '')}_v(\d+)\.cdf")
            name = (
                None
                if policy == "always"
                else newest_local_version(files.locations(directory), pattern)
            )
            if policy == "always" or (name is None and policy == "missing"):
                if directory not in listings:
                    listings[directory] = list_archive_files(f"{_BASE}{directory}/")
                name = newest_version(listings[directory], pattern)
            path = None if name is None else files.fetch(f"{directory}/{name}", download=policy)
            if path is None:
                absent.append(day)
                continue
            paths.append(path)
            arrays.append(self._read(path))
        if absent and missing != "empty":
            message = (
                f"{self.dataset.upper()} has no file for {len(absent)} days: "
                f"{', '.join(absent[:5])}"
            )
            if missing == "error":
                raise DatasetNotFoundError(message)
            warnings.warn(message, UserWarning, stacklevel=2)
        if arrays:
            data = xr.concat(arrays, dim="time").sortby("time")
            start = np.datetime64(selected.start.replace(tzinfo=None), "ns")
            stop = np.datetime64(selected.stop.replace(tzinfo=None), "ns")
            times = data.time.values
            data = data.isel(time=np.flatnonzero((times >= start) & (times < stop)))
        else:
            data = self._array(
                np.empty((0, 3) if self.schema().dims == _XYZ else 0),
                np.empty(0, dtype="datetime64[ns]"),
            )
            if self.quality_name is not None:
                data = data.assign_coords(data_quality=("time", np.empty(0)))
            if self.dataset == "wi_h0_mfi":
                data = data.assign_coords(
                    sample_count=("time", np.empty(0)),
                    instrument_mode=("time", np.empty(0)),
                    rms_gse=(_XYZ, np.empty((0, 3)), {"units": "nT"}),
                )
        schema = self.schema()
        data.name = schema.name
        data.attrs.update(units=schema.units, dataset_id=self.dataset.upper(), time_scale="UTC")
        if schema.frame is not None:
            data.attrs["frame"] = schema.frame
        return SopranArray(schema.name, selected, schema, tuple(paths), xr=data)

    def _array(self, values: np.ndarray, times: np.ndarray) -> xr.DataArray:
        import xarray as xr

        if self.schema().dims == _XYZ:
            return xr.DataArray(
                values.reshape(-1, 3),
                dims=_XYZ,
                coords={"time": times, "component": ["x", "y", "z"]},
            )
        return xr.DataArray(values.reshape(-1), dims=("time",), coords={"time": times})

    def _read(self, path: Path) -> xr.DataArray:
        cdf = open_cdf(path, extra="wind")
        epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
        if not isinstance(epoch, str):
            raise DecodeError(f"{self.cdf_name} in {path} has no CDF epoch dependency")
        times = cdf_epoch(cdf, epoch)
        values = cdf_values(cdf, self.cdf_name, rows=times.size)
        data = self._array(values, times)
        if self.quality_name is not None:
            flags = cdf_values(cdf, self.quality_name, rows=times.size)
            data = data.assign_coords(
                data_quality=("time", flags, {"source_variable": self.quality_name})
            )
        if self.dataset == "wi_h0_mfi":
            data = data.assign_coords(
                sample_count=("time", cdf_values(cdf, "NUM_PTS", rows=times.size)),
                instrument_mode=("time", cdf_values(cdf, "MAG_MODE", rows=times.size)),
                rms_gse=(
                    _XYZ,
                    cdf_values(cdf, "BRMSGSE", rows=times.size).reshape(-1, 3),
                    {"units": "nT"},
                ),
            )
        return data


class WindSwe:
    def __init__(self, mission: Wind) -> None:
        self.proton_density = WindVariable(mission, _DENSITY, "wi_k0_swe", "Np", "QF_Np")
        self.velocity = WindVariable(mission, _VELOCITY, "wi_k0_swe", "V_GSE", "QF_V")
        self.thermal_speed = WindVariable(mission, _THERMAL_SPEED, "wi_k0_swe", "THERMAL_SPD")

    def schema(self) -> InstrumentSchema:
        return WIND_SWE_SCHEMA


class WindMfi:
    def __init__(self, mission: Wind) -> None:
        self.magnetic_field = WindVariable(mission, _FIELD, "wi_h0_mfi", "BGSE")

    def schema(self) -> InstrumentSchema:
        return WIND_MFI_SCHEMA


class Wind:
    """SWE plasma and MFI field on the spacecraft's original observation times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "wind", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.swe = WindSwe(self)
        self.mfi = WindMfi(self)

    @classmethod
    def from_view(cls, view: View) -> Wind:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )
