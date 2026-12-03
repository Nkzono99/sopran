"""Native Diviner channel and detector records from the PDS RDR archive."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from zipfile import ZipFile

import numpy as np
import pandas as pd

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.pages import ProductDocumentation
from sopran.core.plan import LoadPlan
from sopran.core.schema import VariableSchema

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.maps import Region

    from .api import Moon

_BASE = "https://pds-geosciences.wustl.edu/lro/lro-l-dlre-4-rdr-v1/"
_COLUMNS = [
    "date",
    "utc",
    "jdate",
    "orbit",
    "sundist",
    "sunlat",
    "sunlon",
    "sclk",
    "sclat",
    "sclon",
    "scrad",
    "scalt",
    "el_cmd",
    "az_cmd",
    "af",
    "orientlat",
    "orientlon",
    "c",
    "det",
    "vlookx",
    "vlooky",
    "vlookz",
    "radiance",
    "tb",
    "clat",
    "clon",
    "cemis",
    "csunzen",
    "csunazi",
    "cloctime",
    "qca",
    "qge",
    "qmi",
]
_UNITS = {
    "sundist": "AU",
    "scrad": "km",
    "scalt": "km",
    "radiance": "W/(m^2 sr)",
    "cloctime": "h",
    **dict.fromkeys(
        [
            "sunlat",
            "sunlon",
            "sclat",
            "sclon",
            "el_cmd",
            "az_cmd",
            "orientlat",
            "orientlon",
            "clat",
            "clon",
            "cemis",
            "csunzen",
            "csunazi",
        ],
        "deg",
    ),
}


def _paths(time: TimeRange) -> tuple[str, ...]:
    # The physical sample timestamps straddle nominal 10-minute file boundaries.
    start = time.start - timedelta(seconds=1)
    current = start.replace(minute=start.minute // 10 * 10, second=0, microsecond=0)
    paths = []
    while current < time.stop + timedelta(seconds=1):
        if current >= datetime(2009, 7, 5, tzinfo=time.start.tzinfo):
            volume = "lrodlr_1001" if current.year < 2017 else "lrodlr_1002"
            paths.append(f"{volume}/data/{current:%Y/%Y%m/%Y%m%d/%Y%m%d%H%M}_rdr.zip")
        current += timedelta(minutes=10)
    return tuple(paths)


class DivinerRdr(ProductDocumentation):
    title = "Diviner RDR"
    docs_path = "data/moon/diviner/"
    description = "Native detector records with spacecraft times and lunar footprints."
    example_code = 'data = spn.moon.diviner_rdr.load(spn.period("2010-01-01", "2010-01-01T00:10"))'

    def schema(self) -> VariableSchema:
        return VariableSchema("diviner_rdr", ("sample",), time_scale="UTC")

    def __init__(self, body: Moon) -> None:
        self.body = body

    def _time(self, time: TimeRange | None) -> TimeRange:
        if time is None and self.body.view is not None:
            time = self.body.view.time
        if time is None:
            raise ValueError("Diviner RDR requires a TimeRange or a View with a time selection")
        return time

    def plan(self, time: TimeRange | None = None) -> LoadPlan:
        selected = self._time(time)
        files = ArchiveFiles(self.body.store, "moon", "pds-diviner-rdr", _BASE)
        return LoadPlan("moon.diviner_rdr", selected,
                        tuple(files.planned(path) for path in _paths(selected)),
                        download=self.body.download)

    def load(
        self,
        time: TimeRange | None = None,
        *,
        channel: int | None = None,
        region: Region | None = None,
        download: DownloadMode | None = None,
        missing: Literal["empty", "error"] = "empty",
    ) -> xr.Dataset:
        """Return detector records on a sample axis with per-record UTC and footprints."""

        import xarray as xr

        selected = self._time(time)
        if missing not in {"empty", "error"}:
            raise ValueError("missing must be 'empty' or 'error'")
        if region is None and self.body.view is not None:
            region = self.body.view.region
        files = ArchiveFiles(self.body.store, "moon", "pds-diviner-rdr", _BASE)
        policy = self.body.download if download is None else resolve_download_mode(download)
        frames = []
        sources = []
        for rel in _paths(selected):
            path = files.fetch(rel, download=policy)
            if path is None:
                continue
            frames.append(self.read_product(path, time=selected, channel=channel, region=region))
            sources.append(str(path))
        if not frames and missing == "error":
            raise DatasetNotFoundError(f"No Diviner RDR ZIP files for {selected}")
        data = (
            xr.concat(frames, dim="sample").sortby("time") if frames else _dataset(pd.DataFrame())
        )
        data.attrs.update(source="LRO Diviner RDR", source_files=tuple(sources))
        return data

    def read_product(
        self,
        path: Path | str,
        *,
        time: TimeRange | None = None,
        channel: int | None = None,
        region: Region | None = None,
    ) -> xr.Dataset:
        if channel is not None and channel not in range(1, 10):
            raise ValueError("Diviner channel must be between 1 and 9")
        if region is not None and (
            region.body != "moon"
            or region.lon_direction != "east_positive"
            or region.lat_type != "planetocentric"
        ):
            raise ValueError("Diviner uses east-positive planetocentric lunar coordinates")
        frames = []
        with ZipFile(path) as archive:
            tables = [name for name in archive.namelist() if name.lower().endswith("_rdr.tab")]
            if len(tables) != 1:
                raise DecodeError(f"Expected one Diviner RDR table in {path}")
            with archive.open(tables[0]) as stream:
                for frame in pd.read_csv(
                    stream,
                    names=_COLUMNS,
                    header=None,
                    comment="#",
                    skipinitialspace=True,
                    chunksize=100_000,
                    dtype={"sclk": str},
                    na_values=["-9999", "-9999.0"],
                ):
                    if channel is not None:
                        frame = frame[frame.c == channel]
                    if region is not None:
                        lo, hi = region.lon
                        lon = frame.clon % 360
                        if region.lon_domain == "-180_180":
                            lon = (lon + 180) % 360 - 180
                            lon = lon.mask((lon == -180) & (frame.clon > 0), 180)
                        inside = (
                            (lon >= lo) | (lon <= hi)
                            if region.crosses_lon_boundary
                            else lon.between(lo, hi)
                        )
                        frame = frame[inside & frame.clat.between(*region.lat)]
                    if frame.empty:
                        continue
                    dates = pd.to_datetime(frame.date, format="%d-%b-%Y", utc=True)
                    times = dates + pd.to_timedelta(frame.utc)
                    if time is not None:
                        keep = (times >= time.start) & (times < time.stop)
                        frame, times = frame[keep], times[keep]
                    frames.append(frame.assign(time=times.to_numpy(dtype="datetime64[ns]")))
        data = _dataset(pd.concat(frames, ignore_index=True) if frames else pd.DataFrame())
        data.attrs.update(source="LRO Diviner RDR", source_files=(str(path),))
        return data


def _dataset(frame: pd.DataFrame) -> xr.Dataset:
    import xarray as xr

    times = frame["time"].to_numpy() if "time" in frame else np.empty(0, dtype="datetime64[ns]")
    variables = {
        name: (
            "sample",
            frame[name].to_numpy()
            if name in frame
            else np.empty(0, dtype=str if name == "sclk" else float),
            {"units": _UNITS[name]} if name in _UNITS else {},
        )
        for name in _COLUMNS[2:]
    }
    result = xr.Dataset(
        variables, coords={"time": ("sample", times, {"time_scale": "UTC"})},
        attrs={"frame": "MOON_ME"},
    ).set_coords(["c", "det", "clat", "clon"])
    result.clat.attrs.update(frame="MOON_ME", latitude_type="planetocentric")
    result.clon.attrs.update(frame="MOON_ME", positive="east", lon_domain="0_360")
    channels = result.c.values
    units = np.select(
        [np.isin(channels, [1, 2]), np.isin(channels, range(3, 10))], ["1", "K"], default=""
    )
    result.tb.attrs["description"] = (
        "Relative solar radiance in channels 1–2 and brightness temperature in channels 3–9"
    )
    result.sclk.attrs["description"] = (
        "Packed spacecraft clock: seconds followed by a 16-bit tick counter"
    )
    return result.assign_coords(tb_units=("sample", units))
