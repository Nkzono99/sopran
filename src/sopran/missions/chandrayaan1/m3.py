"""M³ Level 2 reflectance and co-registered Level 1B pixel locations."""

from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from sopran.core.archive import (
    ArchiveFiles,
    list_archive_files,
    newest_local_version,
    newest_version,
)
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import BackendError, DatasetNotFoundError, DecodeError
from sopran.core.pages import ProductDocumentation
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import VariableSchema

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange

    from .mission import Chandrayaan1

_BASE = "https://pds-imaging.jpl.nasa.gov/data/m3/"
_ID = re.compile(r"M3[GT](\d{8})T\d{6}")


class MoonMineralogyMapper(ProductDocumentation):
    title = "Moon Mineralogy Mapper"
    description = "Level 2 reflectance and pixel locations for an orbital strip."
    docs_path = "data/chandrayaan1/"
    example_code = 'strip = spn.chandrayaan1.m3.load("M3G20081118T222604")'

    def schema(self) -> VariableSchema:
        return VariableSchema("reflectance", ("wavelength", "line", "pixel"), units="1")

    def __init__(self, mission: Chandrayaan1) -> None:
        self.mission = mission

    def _directories(self, observation: str) -> tuple[str, str]:
        match = _ID.fullmatch(observation)
        if match is None:
            raise ValueError("Use the M³ observation ID, for example M3G20081118T222604")
        date = match[1]
        phase = "20081118_20090214" if date < "20090415" else "20090415_20090816"
        return f"CH1M3_0004/DATA/{phase}/{date[:6]}/L2/", f"CH1M3_0003/DATA/{phase}/{date[:6]}/L1B/"

    def plan(
        self,
        observation: str | None = None,
        *,
        wavelength_nm: float | None = None,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        selected = time or (self.mission.view.time if self.mission.view else None)
        policy = download or self.mission.download
        parameters = {"observation": observation, "wavelength_nm": wavelength_nm}
        if observation is None:
            return LoadPlan(
                "chandrayaan1.m3",
                selected,
                parameters=parameters,
                download=policy,
                notes=("Select an M³ observation ID.",),
            )
        archive = ArchiveFiles(self.mission.store, "chandrayaan1", "pds-imaging", _BASE)
        entries: list[PlannedFile] = []
        directories = self._directories(observation)
        for directory, kind, level in zip(directories, ("RFL", "LOC"), ("L2", "L1B"), strict=True):
            pattern = re.compile(rf"{observation}_V(\d+)_{kind}\.HDR", re.IGNORECASE)
            name = newest_local_version(archive.locations(directory), pattern)
            stem = name[:-7] if name else f"{observation}_V*_"
            for suffix in (
                kind + ".HDR",
                kind + ".IMG",
                level + ".LBL",
                *(("TIM.TAB",) if kind == "LOC" else ()),
            ):
                entries.append(archive.planned(directory + stem + suffix, time=selected))
        return LoadPlan(
            "chandrayaan1.m3",
            selected,
            tuple(entries),
            parameters,
            policy,
            tuple(_BASE + directory for directory in directories),
        )

    def load(
        self,
        observation: str,
        *,
        wavelength_nm: float | None = None,
        time: TimeRange | None = None,
        download: DownloadMode | None = None,
    ) -> xr.Dataset:
        """Load one named orbital strip, optionally reading a single spectral band into memory."""

        files = ArchiveFiles(self.mission.store, "chandrayaan1", "pds-imaging", _BASE)
        policy = self.mission.download if download is None else resolve_download_mode(download)
        paths: list[Path] = []
        source_files: list[str] = []
        timings: Path | None = None
        for directory, kind, level in zip(
            self._directories(observation), ("RFL", "LOC"), ("L2", "L1B"), strict=True
        ):
            pattern = re.compile(rf"{observation}_V(\d+)_{kind}\.HDR", re.IGNORECASE)
            name = (
                None
                if policy == "always"
                else newest_local_version(files.locations(directory), pattern)
            )
            if policy == "always" or (name is None and policy == "missing"):
                name = newest_version(list_archive_files(_BASE + directory), pattern)
            if name is None:
                raise DatasetNotFoundError(
                    f"Missing M³ {kind} for {observation}: {_BASE}{directory}"
                )
            stem = name[:-7]
            header = files.fetch(directory + name, download=policy)
            image = files.fetch(f"{directory}{stem}{kind}.IMG", download=policy)
            if header is None or image is None:
                raise DatasetNotFoundError(
                    f"Incomplete M³ {kind} for {observation}: {_BASE}{directory}"
                )
            paths.append(image)
            source_files.extend((str(header), str(image)))
            label = files.fetch(f"{directory}{stem}{level}.LBL", download=policy)
            if label is not None:
                source_files.append(str(label))
            if kind == "LOC":
                timings = files.fetch(f"{directory}{stem}TIM.TAB", download=policy)
                if timings is None:
                    raise DatasetNotFoundError(
                        f"Missing M³ image line times: {_BASE}{directory}{stem}TIM.TAB"
                    )
                source_files.append(str(timings))
        selected = time or (self.mission.view.time if self.mission.view is not None else None)
        result = self.read_product(
            paths[0], paths[1], timing=timings, wavelength_nm=wavelength_nm, time=selected
        )
        result.attrs.update(observation_id=observation, source_files=tuple(source_files))
        return result

    def read_product(
        self,
        reflectance: Path | str,
        location: Path | str,
        *,
        wavelength_nm: float | None = None,
        timing: Path | str | None = None,
        time: TimeRange | None = None,
    ) -> xr.Dataset:
        """Read matching ENVI RFL and LOC arrays and their neighbouring HDR files."""

        import xarray as xr

        try:
            import rasterio
            from rasterio.errors import NotGeoreferencedWarning
            from rasterio.windows import Window
        except ImportError as exc:
            raise BackendError('Install "sopran[chandrayaan1]" for M³ reflectance') from exc

        if time is not None and timing is None:
            raise ValueError("M³ time selection requires the matching TIM.TAB")
        if wavelength_nm is not None and not np.isfinite(wavelength_nm):
            raise ValueError("wavelength_nm must be finite")
        reflectance, location = Path(reflectance), Path(location)
        timestamps: np.ndarray | None = None
        rows: np.ndarray | None = None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            with rasterio.open(reflectance) as rfl, rasterio.open(location) as loc:
                if rfl.shape != loc.shape or loc.count != 3:
                    raise DecodeError("M³ reflectance and location grids do not match")
                lines = np.arange(1, rfl.height + 1)
                if timing is not None:
                    table = pd.read_csv(timing, sep=r"\s+", header=None, usecols=[0, 1])
                    timestamps = pd.to_datetime(
                        table[1], format="ISO8601", utc=True, errors="coerce"
                    ).to_numpy(dtype="datetime64[ns]")
                    if not np.array_equal(table[0].to_numpy(), lines) or np.isnat(timestamps).any():
                        raise DecodeError(f"Invalid M³ image line times or line numbers: {timing}")
                tags = rfl.tags(ns="ENVI")
                if "wavelength" not in tags:
                    raise DecodeError(f"Missing M³ wavelength table: {reflectance}")
                wavelength = np.fromstring(tags["wavelength"].strip("{}"), sep=",")
                if wavelength.size != rfl.count or not np.isfinite(wavelength).all():
                    raise DecodeError(f"Invalid M³ wavelength table: {reflectance}")
                if wavelength_nm is None:
                    bands = list(range(1, rfl.count + 1))
                else:
                    bands = [int(np.argmin(np.abs(wavelength - wavelength_nm))) + 1]
                window = None
                if time is not None and timestamps is not None:
                    start = np.datetime64(time.start.replace(tzinfo=None), "ns")
                    stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
                    rows = np.flatnonzero((timestamps >= start) & (timestamps < stop))
                    if rows.size:
                        window = Window(0, int(rows[0]), rfl.width, int(rows[-1] - rows[0] + 1))
                if rows is not None and not rows.size:
                    values = np.empty((len(bands), 0, rfl.width), dtype="float32")
                    locations = np.empty((3, 0, rfl.width), dtype="float64")
                else:
                    values = (
                        rfl.read(bands, window=window, masked=True)
                        .astype("float32", copy=False)
                        .filled(np.nan)
                    )
                    locations = (
                        loc.read(window=window, masked=True)
                        .astype("float64", copy=False)
                        .filled(np.nan)
                    )
                    if rows is not None and window is not None and rows.size != window.height:
                        offsets = rows - rows[0]
                        values, locations = values[:, offsets, :], locations[:, offsets, :]
        lon, lat, radius = locations
        dims = ("line", "pixel")
        result = xr.Dataset(
            {"reflectance": (("wavelength", *dims), values, {"units": "1"})},
            coords={
                "wavelength": ("wavelength", wavelength[np.array(bands) - 1], {"units": "nm"}),
                "lon": (dims, lon, {"units": "deg", "positive": "east"}),
                "lat": (dims, lat, {"units": "deg", "type": "planetocentric"}),
                "radius": (dims, radius, {"units": "m"}),
            },
            attrs={
                "source": "Chandrayaan-1 M³ L2 reflectance / L1B location",
                "frame": "MOON_ME",
                "source_files": (str(reflectance), str(location)),
            },
        )
        if timestamps is not None:
            if rows is not None:
                lines, timestamps = lines[rows], timestamps[rows]
            result = result.assign_coords(
                line=lines, time=("line", timestamps, {"time_scale": "UTC"})
            )
            result.attrs["source_files"] += (str(timing),)
        return result
