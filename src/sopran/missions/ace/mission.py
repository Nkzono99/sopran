"""ACE Level 2 magnetometer and solar wind plasma measurements at L1."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.cdf import cdf_epoch, cdf_values, open_cdf
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DecodeError
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.spdf import daily_cdf_paths, select_cdf_interval
from sopran.core.store import Store
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.view import View

_BASE = "https://spdf.gsfc.nasa.gov/pub/data/ace/"
_MAG = "mag/level_2_cdaweb/mfi_h0"
_SWEPAM = "swepam/level_2_cdaweb/swe_h0"
_FIELD = VariableSchema("magnetic_field", ("time", "component"), "nT", frame="GSE")
_MAGNITUDE = VariableSchema(
    "magnetic_field_magnitude", ("time",), "nT", description="Provider's mean field magnitude."
)
_DENSITY = VariableSchema("proton_density", ("time",), "cm^-3")
_SPEED = VariableSchema("proton_speed", ("time",), "km/s")
_VELOCITY = VariableSchema("velocity", ("time", "component"), "km/s", frame="GSE")
_TEMPERATURE = VariableSchema("radial_proton_temperature", ("time",), "K")
_POSITION = VariableSchema(
    "spacecraft_position",
    ("time", "component"),
    "km",
    frame="GSE",
    description="ACE position relative to Earth's center at the SWEPAM observation time.",
)
ACE_MAG_SCHEMA = InstrumentSchema("ace", "mag", (_FIELD, _MAGNITUDE))
ACE_SWEPAM_SCHEMA = InstrumentSchema(
    "ace", "swepam", (_DENSITY, _VELOCITY, _SPEED, _TEMPERATURE, _POSITION)
)


@dataclass(frozen=True)
class AceVariable:
    mission: Ace
    definition: VariableSchema
    cdf_name: str
    directory: str
    dataset: str

    def schema(self) -> VariableSchema:
        return self.definition

    def _array(self, path: Path | None) -> xr.DataArray:
        import xarray as xr

        vector = "component" in self.definition.dims
        times = np.empty(0, dtype="datetime64[ns]")
        values = np.empty((0, 3) if vector else (0,))
        quality = np.empty(0)
        if path is not None:
            cdf = open_cdf(path, extra="ace")
            epoch = cdf.varattsget(self.cdf_name).get("DEPEND_0")
            if not isinstance(epoch, str):
                raise DecodeError(f"Missing epoch dependency for {self.cdf_name} in {path}")
            times = cdf_epoch(cdf, epoch)
            values = cdf_values(cdf, self.cdf_name, rows=times.size)
            if values.shape != ((times.size, 3) if vector else (times.size,)):
                raise DecodeError(f"Unexpected shape {values.shape} for {self.cdf_name} in {path}")
            if self.dataset == "ac_h0_mfi":
                quality = cdf_values(cdf, "Q_FLAG", rows=times.size)
        data = xr.DataArray(values, dims=self.definition.dims, coords={"time": times})
        if vector:
            data = data.assign_coords(component=["x", "y", "z"])
        if self.dataset == "ac_h0_mfi":
            data = data.assign_coords(data_quality=("time", quality, {"source_variable": "Q_FLAG"}))
        return data

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: Literal["empty", "warn", "error"] = "empty",
    ) -> SopranArray:
        """Load the native UTC interval-start records in the half-open selection."""
        selected = time if time is not None else self.mission.time
        if selected is None:
            raise ValueError("ACE requires a TimeRange or a View with a time selection")
        policy = self.mission.download if download is None else resolve_download_mode(download)
        paths = daily_cdf_paths(
            self.mission.files, self.directory, self.dataset, selected, policy, missing
        )
        data = (
            select_cdf_interval([self._array(path) for path in paths], selected)
            if paths
            else self._array(None)
        )
        data.name = self.definition.name
        data.attrs.update(
            units=self.definition.units,
            dataset_id=self.dataset.upper(),
            source_variable=self.cdf_name,
            time_scale="UTC",
            time_reference="interval_start",
        )
        if self.definition.frame:
            data.attrs["frame"] = self.definition.frame
        return SopranArray(self.definition.name, selected, self.definition, tuple(paths), xr=data)


class AceMag:
    def __init__(self, mission: Ace) -> None:
        self.magnetic_field = AceVariable(mission, _FIELD, "BGSEc", _MAG, "ac_h0_mfi")
        self.magnetic_field_magnitude = AceVariable(
            mission, _MAGNITUDE, "Magnitude", _MAG, "ac_h0_mfi"
        )

    def schema(self) -> InstrumentSchema:
        return ACE_MAG_SCHEMA


class AceSwepam:
    def __init__(self, mission: Ace) -> None:
        self.proton_density = AceVariable(mission, _DENSITY, "Np", _SWEPAM, "ac_h0_swe")
        self.velocity = AceVariable(mission, _VELOCITY, "V_GSE", _SWEPAM, "ac_h0_swe")
        self.proton_speed = AceVariable(mission, _SPEED, "Vp", _SWEPAM, "ac_h0_swe")
        self.spacecraft_position = AceVariable(
            mission, _POSITION, "SC_pos_GSE", _SWEPAM, "ac_h0_swe"
        )
        self.radial_proton_temperature = AceVariable(
            mission, _TEMPERATURE, "Tpr", _SWEPAM, "ac_h0_swe"
        )

    def schema(self) -> InstrumentSchema:
        return ACE_SWEPAM_SCHEMA


class Ace:
    """ACE Level 2 MAG field and SWEPAM plasma at spacecraft observation times."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        self.files = ArchiveFiles(store or Store(), "ace", "nasa-spdf", _BASE)
        self.download = resolve_download_mode(download)
        self.time = time
        self.mag = AceMag(self)
        self.swepam = AceSwepam(self)

    @classmethod
    def from_view(cls, view: View) -> Ace:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )
