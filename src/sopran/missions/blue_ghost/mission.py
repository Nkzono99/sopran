"""Calibrated 1 Hz Blue Ghost 1 LMS magnetic and electric field time series."""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    from sopran.core.plotting import PlotItem, PlotResult
    from sopran.core.view import View

_BASE = "https://pds-ppi.igpp.ucla.edu/annex/clps_to_19d_lms/"
_DOCS = public_doc_urls("data/blue-ghost/")
_SITE = "https://lroc.im-ldi.com/images/1400"
_FIRST_DAY, _LAST_DAY = "2025-03-03", "2025-03-16"
_TIME_COLUMNS = ("Year", "Month", "Day", "Hour", "Minute")
_FRAME = "Blue Ghost local east-north-up"
MissingMode = Literal["empty", "warn", "error"]

_MAGNETIC_FIELD = VariableSchema(
    name="magnetic_field",
    dims=("time", "component"),
    units="nT",
    frame=_FRAME,
    description="Calibrated LMS magnetic field in local east, north and up components.",
)
_ELECTRIC_FIELD = VariableSchema(
    name="electric_field",
    dims=("time", "component"),
    units="mV/m",
    frame=_FRAME,
    description="Calibrated horizontal LMS electric field derived from differential voltages.",
)
LMS_SCHEMA = InstrumentSchema(
    mission="blue_ghost",
    instrument="lms",
    variables=(_MAGNETIC_FIELD, _ELECTRIC_FIELD),
)


class BlueGhost:
    """Blue Ghost Mission 1 with Lunar Magnetotelluric Sounder products."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        view: View | None = None,
    ) -> None:
        self.store = store or Store()
        self.download = resolve_download_mode(download)
        self.view = view
        self.lms = Lms(self)

    @classmethod
    def from_view(cls, view: View) -> BlueGhost:
        return cls(
            store=view.project.store,
            download=resolve_download_mode(view.context.download),
            view=view,
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        url = _DOCS[language]
        return GuidePage(
            "Blue Ghost LMS",
            f"[Blue Ghost LMS]({url})",
            "NASA PDS PPI",
            url=url,
            language=language,
            available_languages=("ja", "en"),
            urls=_DOCS,
            translations={lang: f"[Blue Ghost LMS]({page})" for lang, page in _DOCS.items()},
        )

    def info(self) -> InfoPage:
        return InfoPage("Blue Ghost 1", ("lms: calibrated 1 Hz electric and magnetic fields",))


class Lms:
    def __init__(self, mission: BlueGhost) -> None:
        self.mission = mission
        self.magnetic_field = LmsField(
            mission,
            _MAGNETIC_FIELD,
            "data_cal_mag",
            "MAG",
            ("B_E_[nT]", "B_N_[nT]", "B_U_[nT]"),
            ("east", "north", "up"),
        )
        self.electric_field = LmsField(
            mission,
            _ELECTRIC_FIELD,
            "data_cal_diffe",
            "DiffE",
            ("Ex_[mV/m]", "Ey_[mV/m]"),
            ("east", "north"),
        )

    def schema(self) -> InstrumentSchema:
        return LMS_SCHEMA

    def info(self) -> InfoPage:
        return self.mission.info()

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language)


@dataclass(frozen=True)
class LmsLoadPlan:
    dataset_id: str
    time: TimeRange
    remote_files: tuple[str, ...]


@dataclass(frozen=True)
class LmsField:
    mission: BlueGhost
    variable: VariableSchema
    collection: str
    prefix: str
    columns: tuple[str, ...]
    components: tuple[str, ...]

    def schema(self) -> VariableSchema:
        return self.variable

    def info(self) -> InfoPage:
        return InfoPage(self.variable.name, (self.variable.description,))

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language)

    def example(self) -> GuidePage:
        return GuidePage(
            "Blue Ghost LMS example",
            f"```python\nspn.blue_ghost.lms.{self.variable.name}.load(spn.day('2025-03-04'))\n```",
            "NASA PDS PPI",
        )

    def plan(self, time: TimeRange | None = None) -> LmsLoadPlan:
        view = self.mission.view
        time = time or (view.time if view else None)
        if time is None:
            raise ValueError("Pass a TimeRange or use a View with time")
        paths = (
            f"{self.collection}/SCI/lms_{self.prefix}_{day.replace('-', '')}_1.csv"
            for day in time.days()
            if _FIRST_DAY <= day <= _LAST_DAY
        )
        return LmsLoadPlan(
            f"blue_ghost.lms.{self.variable.name}", time, tuple(_BASE + path for path in paths)
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Load the 1 Hz products on a half-open UTC range."""
        import xarray as xr

        if missing not in ("empty", "warn", "error"):
            raise ValueError("missing must be 'empty', 'warn', or 'error'")
        plan = self.plan(time)
        policy = self.mission.download if download is None else resolve_download_mode(download)
        archive = ArchiveFiles(self.mission.store, "blue_ghost", "pds-ppi", _BASE)
        paths = []
        tables = []
        unavailable = [day for day in plan.time.days() if not _FIRST_DAY <= day <= _LAST_DAY]
        for url in plan.remote_files:
            path = archive.fetch(url.removeprefix(_BASE), download=policy)
            if path is None:
                unavailable.append(url)
                continue
            paths.append(path)
            tables.append(_read_field(path, self.columns))
        if unavailable:
            message = f"LMS tables unavailable for {plan.time}: {', '.join(unavailable)}"
            if missing == "error":
                raise DatasetNotFoundError(message)
            if missing == "warn":
                warnings.warn(message, UserWarning, stacklevel=2)
        if tables:
            frame = pd.concat(tables).sort_index()
            if frame.index.has_duplicates:
                raise DecodeError("Duplicate calibrated LMS observation timestamps")
            frame = frame[(frame.index >= plan.time.start) & (frame.index < plan.time.stop)]
            times = frame.index.to_numpy(dtype="datetime64[ns]")
            values = frame.loc[:, list(self.columns)].to_numpy(dtype=float)
            unix_time = frame["Unix_Time"].to_numpy(dtype=float)
        else:
            times = np.empty(0, dtype="datetime64[ns]")
            values = np.empty((0, len(self.columns)), dtype=float)
            unix_time = np.empty(0, dtype=float)
        array = xr.DataArray(
            values,
            dims=self.variable.dims,
            coords={
                "time": times,
                "component": list(self.components),
                "unix_time_reported": ("time", unix_time, {"units": "s since 1970-01-01 UTC"}),
            },
            name=self.variable.name,
            attrs={
                "units": self.variable.units,
                "frame": self.variable.frame,
                "description": self.variable.description,
                "sample_rate_hz": 1,
                "landing_site_lat_deg": 18.56,
                "landing_site_east_lon_deg": 61.81,
                "landing_site_source": _SITE,
                "time_scale": "UTC",
            },
        )
        return SopranArray(
            name=self.variable.name,
            time=plan.time,
            schema=self.variable,
            files=tuple(paths),
            xr=array,
        )

    def lines(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> PlotItem:
        from sopran.core.plotting import PlotItem

        return PlotItem(
            kind="line",
            data=lambda: self.load(time, download=download, missing=missing).to_xarray(),
            x="time",
            name=self.variable.name,
            value_label=f"{self.variable.name} [{self.variable.units}]",
        )

    def plot(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> PlotResult:
        from sopran.core.plotting import stack

        return stack(self.lines(time, download=download, missing=missing)).plot()


def _read_field(path: Path, columns: tuple[str, ...]) -> pd.DataFrame:
    try:
        table = pd.read_csv(path, usecols=[*_TIME_COLUMNS, "Second", "Unix_Time", *columns])
        calendar = pd.to_datetime(
            table.loc[:, list(_TIME_COLUMNS)].rename(columns=str.lower), utc=True
        )
        table.index = pd.DatetimeIndex(calendar + pd.to_timedelta(table["Second"], unit="s"))
        if table.index.hasnans:
            raise ValueError("Missing UTC timestamp")
        return table[["Unix_Time", *columns]].astype(float)
    except (TypeError, ValueError) as exc:
        raise DecodeError(f"Invalid calibrated LMS table: {path}") from exc
