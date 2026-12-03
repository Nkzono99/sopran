"""NASA OMNI2 hourly near-Earth solar wind, interplanetary field and geomagnetic indices."""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import pandas as pd

from sopran.core.availability import (
    Availability,
    MissingMode,
    MissingUnit,
    validate_missing_mode,
)
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.data import SopranArray
from sopran.core.errors import DownloadError
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.plotting import PlotItem, PlotResult
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange, period
from sopran.core.time import year as year_range

from ._common import (
    SPDF_OMNI_URL,
    example_page,
    guide_page,
    hourly_provider_path,
    intersection,
    omni_files,
    time_range,
)
from .hro import OmniHighResolution, OmniHroVariable

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.view import View

BASE_URL = SPDF_OMNI_URL + "low_res_omni/"
DOCUMENTATION = "https://omniweb.gsfc.nasa.gov/html/ow_data.html"
#: First year of the OMNI2 hourly files (``omni2_1963.dat``).
FIRST_YEAR = 1963
RESOLUTION_SECONDS = 3600

# One-based OMNI2 ASCII columns. Kp is stored as ten times its physical index.
_COLUMNS = {
    "imf_spacecraft_id": (5, 99.0, "1", None, 1.0),
    "plasma_spacecraft_id": (6, 99.0, "1", None, 1.0),
    "imf_sample_count": (7, 999.0, "1", None, 1.0),
    "plasma_sample_count": (8, 999.0, "1", None, 1.0),
    "b_magnitude": (9, 999.9, "nT", None, 1.0),
    "bx_gse": (13, 999.9, "nT", "GSE", 1.0),
    "by_gse": (14, 999.9, "nT", "GSE", 1.0),
    "bz_gse": (15, 999.9, "nT", "GSE", 1.0),
    "by_gsm": (16, 999.9, "nT", "GSM", 1.0),
    "bz_gsm": (17, 999.9, "nT", "GSM", 1.0),
    "temperature": (23, 9999999.0, "K", None, 1.0),
    "density": (24, 999.9, "cm^-3", None, 1.0),
    "speed": (25, 9999.0, "km/s", None, 1.0),
    "alpha_proton_ratio": (28, 9.999, "1", None, 1.0),
    "pressure": (29, 99.99, "nPa", None, 1.0),
    "electric_field": (36, 999.99, "mV/m", None, 1.0),
    "beta": (37, 999.99, "1", None, 1.0),
    "alfven_mach": (38, 999.9, "1", None, 1.0),
    "kp": (39, 99.0, "1", None, 0.1),
    "dst": (41, 99999.0, "nT", None, 1.0),
    "ae": (42, 9999.0, "nT", None, 1.0),
    "al": (53, 99999.0, "nT", None, 1.0),
    "au": (54, 99999.0, "nT", None, 1.0),
    "magnetosonic_mach": (55, 99.9, "1", None, 1.0),
}
_DESCRIPTIONS = {
    "imf_spacecraft_id": "ID of the spacecraft that provided the field average.",
    "plasma_spacecraft_id": "ID of the spacecraft that provided the plasma average.",
    "imf_sample_count": "Number of field samples in the hourly average.",
    "plasma_sample_count": "Number of plasma samples in the hourly average.",
    "b_magnitude": "Mean field magnitude (not the magnitude of the mean vector).",
    "bx_gse": "Mean field x component.",
    "by_gse": "Mean field y component.",
    "bz_gse": "Mean field z component.",
    "by_gsm": "Mean field y component.",
    "bz_gsm": "Mean field z component.",
    "temperature": "Proton temperature.",
    "density": "Proton density.",
    "speed": "Plasma flow speed.",
    "alpha_proton_ratio": "Alpha to proton number density ratio.",
    "pressure": "Published flow pressure (not recomputed).",
    "electric_field": "Published convection electric field index (-V Bz GSM).",
    "beta": "Plasma beta.",
    "alfven_mach": "Alfven Mach number.",
    "kp": "Kp index of the containing 3-hour interval (file value / 10).",
    "dst": "Dst index.",
    "ae": "AE index.",
    "al": "AL index.",
    "au": "AU index.",
    "magnetosonic_mach": "Magnetosonic Mach number.",
}
#: Variables exposed as endpoints on :class:`Omni`; every column is also available
#: through ``Omni.variable(name)``.
HOURLY_ENDPOINTS = (
    "pressure",
    "magnetic_field",
    "b_magnitude",
    "speed",
    "density",
    "temperature",
    "bz_gsm",
    "kp",
    "dst",
    "ae",
    "beta",
    "alfven_mach",
)
HRO_PRODUCTS = ("hro", "hro_1min", "hro2", "hro2_1min")


def _hourly_variable(
    name: str, dims: tuple[str, ...], units: str, frame: str | None, description: str
) -> VariableSchema:
    # OMNI2 records are hourly averages labelled by the start of the hour
    # (ow_data.html: year, day and hour of the averaging interval).
    return VariableSchema(
        name,
        dims,
        units,
        dtype="float64",
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference="interval_start",
        integration_seconds=float(RESOLUTION_SECONDS),
    )


OMNI_HOURLY_SCHEMA = InstrumentSchema(
    "omni",
    "hourly",
    (
        _hourly_variable(
            "magnetic_field",
            ("time", "component"),
            "nT",
            "GSE",
            "Mean interplanetary magnetic field vector (x, y, z).",
        ),
        *(
            _hourly_variable(name, ("time",), spec[2], spec[3], _DESCRIPTIONS[name])
            for name, spec in _COLUMNS.items()
        ),
    ),
)

_GUIDE = {
    "ja": """# OMNI

NASAのOMNI2は、地球近傍の太陽風・惑星間磁場・地磁気指数を1時間ごとにまとめたデータセットです。
SOPRANは年別のテキストファイル（`low_res_omni/omni2_YYYY.dat`）をNASA SPDFから取得してStoreに置き、
`pressure`・`magnetic_field`などの変数を読みます。時刻は各1時間平均の開始（UTC）で、
`sopran.match(..., method="containing")`で観測時刻を含む1時間の値に対応付けられます。

- 1時間値：`omni.pressure`、`omni.magnetic_field`（GSE）、`omni.speed`など。
  `omni.variable(name)`で全列を読めます。
- 1分値・5分値：`omni.hro`、`omni.hro_1min`、`omni.hro2`、`omni.hro2_1min`
  （月別CDF、速度ベクトル付き）。

`plan()`で読むファイルとStoreでの状態を確認でき、`load(missing="warn")`で無い年・月とその理由
（未取得・配布元に無い・提供期間外・記録なし）を通知します。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# OMNI

NASA OMNI2 combines near-Earth solar wind, interplanetary magnetic field and geomagnetic
indices into hourly values. SOPRAN retrieves the yearly text files
(`low_res_omni/omni2_YYYY.dat`) from NASA SPDF into the Store and reads variables such as
`pressure` and `magnetic_field`. Times mark the start of each hourly average (UTC), so
`sopran.match(..., method="containing")` pairs an observation with the hour that contains it.

- Hourly: `omni.pressure`, `omni.magnetic_field` (GSE), `omni.speed`, ...; every column via
  `omni.variable(name)`.
- 1- and 5-minute: `omni.hro`, `omni.hro_1min`, `omni.hro2`, `omni.hro2_1min` (monthly CDF
  files with the velocity vector).

`plan()` lists the files a load reads and their state in the Store; `load(missing="warn")`
reports years and months without data and why (not downloaded, not in the archive, outside the
coverage, no records).

See the public documentation for details: {url}
""",
}


def read_omni_hourly(path: Path | str) -> pd.DataFrame:
    """Read a NASA hourly ASCII file, retaining missing hours and replacing fill values."""
    raw = pd.read_csv(path, sep=r"\s+", header=None)
    if raw.empty or raw.shape[1] < 55 or raw.iloc[:, :55].isna().any().any():
        raise ValueError("Expected OMNI2 hourly ASCII with at least 55 columns")
    stamp = raw.iloc[:, :3].to_numpy(dtype=float)
    if not np.all(np.isfinite(stamp) & (stamp == np.floor(stamp))):
        raise ValueError("OMNI year/day/hour must be finite integers")
    years, days, hours = stamp.astype(int).T
    limits = np.array([366 if calendar.isleap(int(y)) else 365 for y in years])
    if np.any((days < 1) | (days > limits) | (hours < 0) | (hours > 23)):
        raise ValueError("Invalid OMNI day of year or hour")
    index = pd.DatetimeIndex(
        pd.to_datetime(years.astype(str), format="%Y", utc=True)
        + pd.to_timedelta(days - 1, unit="D")
        + pd.to_timedelta(hours, unit="h"),
        name="time",
    )
    if index.has_duplicates or not index.is_monotonic_increasing:
        raise ValueError("OMNI hours must be unique and sorted")
    result = pd.DataFrame(index=index)
    for name, (column, fill, _, _, scale) in _COLUMNS.items():
        values = raw[column - 1].to_numpy(dtype=float)
        result[name] = np.where(np.isclose(values, fill, rtol=0, atol=1e-7), np.nan, values) * scale
    result.attrs.update(_frame_attrs())
    result.attrs["source"] = str(path)
    return result


def _frame_attrs() -> dict[str, Any]:
    return {
        "documentation": DOCUMENTATION,
        "resolution_seconds": RESOLUTION_SECONDS,
        "interval": "[time, time + 1 hour)",
        "context": "near_earth_hourly_proxy_not_local_lunar_measurement",
        "units": {name: spec[2] for name, spec in _COLUMNS.items()},
    }


def _empty_frame() -> pd.DataFrame:
    index = pd.DatetimeIndex([], tz="UTC", name="time")
    frame = pd.DataFrame({name: pd.Series(dtype=float) for name in _COLUMNS}, index=index)
    frame.attrs.update(_frame_attrs())
    return frame


@dataclass(frozen=True)
class OmniData:
    """Loaded hourly data; the scalar field average is not the norm of the mean vector.

    ``availability`` lists the yearly files without data for the interval and why.
    """

    time: TimeRange
    files: tuple[Path, ...]
    dataset: xr.Dataset
    availability: Availability | None = None

    def to_xarray(self) -> xr.Dataset:
        return self.dataset

    def to_dataframe(self) -> pd.DataFrame:
        frame = self.dataset[list(_COLUMNS)].to_dataframe()
        frame.index = pd.DatetimeIndex(frame.index).tz_localize("UTC")
        frame.attrs.update(self.dataset.attrs)
        frame.attrs["units"] = {name: spec[2] for name, spec in _COLUMNS.items()}
        return frame

    @property
    def missing(self) -> tuple[MissingUnit, ...]:
        return () if self.availability is None else self.availability.missing

    def __getitem__(self, name: str) -> SopranArray:
        return SopranArray(
            name=f"omni.{name}",
            time=self.time,
            schema=OMNI_HOURLY_SCHEMA.variable(name),
            files=self.files,
            xr=self.dataset[name],
            availability=self.availability,
        )

    @property
    def pressure(self) -> SopranArray:
        return self["pressure"]

    @property
    def magnetic_field(self) -> SopranArray:
        return self["magnetic_field"]

    @property
    def speed(self) -> SopranArray:
        return self["speed"]

    @property
    def density(self) -> SopranArray:
        return self["density"]

    @property
    def temperature(self) -> SopranArray:
        return self["temperature"]


@dataclass(frozen=True)
class OmniVariable:
    """One OMNI2 hourly variable: ``plan()``, ``load()`` and plots over a time range."""

    mission: Omni
    name: str

    @property
    def dataset_id(self) -> str:
        return f"omni.{self.name}"

    def schema(self) -> VariableSchema:
        return OMNI_HOURLY_SCHEMA.variable(self.name)

    def info(self) -> InfoPage:
        schema = self.schema()
        return InfoPage(
            title=self.dataset_id,
            lines=(
                f"description: {schema.description}",
                f"dims: {', '.join(schema.dims)}",
                f"units: {schema.units}",
                f"frame: {schema.frame or 'none'}",
                f"time: {schema.time_label()}",
                f"source: NASA SPDF OMNI2 hourly files (from {FIRST_YEAR})",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language).with_schema(OMNI_HOURLY_SCHEMA)

    def example(self) -> GuidePage:
        return example_page(
            f"OMNI {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.day("2008-05-01"))
print(view.omni.{self.name}.plan())     # yearly file, Store status, provider URL
data = view.omni.{self.name}.load(missing="warn")
view.omni.{self.name}.plot()
""",
        )

    def plan(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        return self.mission._plan(time, stop, download=download, dataset_id=self.dataset_id)

    def load(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        """Hourly values over ``time`` (``[start, stop)`` on the hour labels)."""

        data = self.mission._load(
            time, stop, download=download, missing=missing, label=self.dataset_id
        )
        return data[self.name]

    def plot(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
        **kwargs: Any,
    ) -> PlotResult:
        kwargs.setdefault("mode", "line")
        data = self.load(time, stop, download=download, missing=missing)
        return cast(PlotResult, data.plot(**kwargs))

    def line(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> PlotItem:
        return self.load(time, stop, download=download, missing=missing).line()


class Omni:
    """OMNI2 hourly access with Store caching and optional view-bound time.

    The 1- and 5-minute high-resolution products are ``hro``, ``hro_1min``,
    ``hro2`` and ``hro2_1min``; they share this Store, policy and time.
    """

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
        timeout_seconds: float = 90.0,
    ) -> None:
        self.store = store or Store()
        self.files = omni_files(self.store, timeout_seconds=timeout_seconds)
        self.download = resolve_download_mode(download)
        self.time = time
        self.timeout_seconds = timeout_seconds
        self.pressure: OmniVariable = OmniVariable(self, "pressure")
        self.magnetic_field: OmniVariable = OmniVariable(self, "magnetic_field")
        self.b_magnitude: OmniVariable = OmniVariable(self, "b_magnitude")
        self.speed: OmniVariable = OmniVariable(self, "speed")
        self.density: OmniVariable = OmniVariable(self, "density")
        self.temperature: OmniVariable = OmniVariable(self, "temperature")
        self.bz_gsm: OmniVariable = OmniVariable(self, "bz_gsm")
        self.kp: OmniVariable = OmniVariable(self, "kp")
        self.dst: OmniVariable = OmniVariable(self, "dst")
        self.ae: OmniVariable = OmniVariable(self, "ae")
        self.beta: OmniVariable = OmniVariable(self, "beta")
        self.alfven_mach: OmniVariable = OmniVariable(self, "alfven_mach")
        shared: dict[str, Any] = {
            "store": self.store,
            "download": self.download,
            "time": time,
            "timeout_seconds": timeout_seconds,
        }
        #: 5-minute HRO (Wind/SWE key-parameter plasma) with the GSE velocity vector.
        self.hro: OmniHighResolution = OmniHighResolution(**shared)
        #: 1-minute HRO.
        self.hro_1min: OmniHighResolution = OmniHighResolution(**shared, resolution="1min")
        #: 5-minute HRO2 (definitive Wind/SWE plasma).
        self.hro2: OmniHighResolution = OmniHighResolution(**shared, product="hro2")
        #: 1-minute HRO2.
        self.hro2_1min: OmniHighResolution = OmniHighResolution(
            **shared, resolution="1min", product="hro2"
        )

    @classmethod
    def from_view(cls, view: View) -> Omni:
        """Build OMNI access whose loads default to the view's time."""

        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )

    def high_resolution(
        self, resolution: str = "5min", *, product: str = "hro"
    ) -> OmniHighResolution:
        """HRO or HRO2 access at ``resolution`` ("1min" or "5min")."""

        if resolution not in ("1min", "5min"):
            raise ValueError("resolution must be '1min' or '5min'")
        if product not in ("hro", "hro2"):
            raise ValueError("product must be 'hro' or 'hro2'")
        attribute = product if resolution == "5min" else f"{product}_{resolution}"
        return cast(OmniHighResolution, getattr(self, attribute))

    def info(self) -> InfoPage:
        return InfoPage(
            title="OMNI",
            lines=(
                "hourly: OMNI2 near-Earth solar wind, IMF and indices (pressure, "
                "magnetic_field, speed, ...; variable(name) for every column)",
                "hro, hro_1min: HRO 5- and 1-minute data at the bow-shock nose",
                "hro2, hro2_1min: HRO2 with definitive Wind/SWE plasma",
                "source: NASA SPDF OMNI archive",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return guide_page("OMNI", language, _GUIDE)

    def example(self) -> GuidePage:
        return example_page(
            "OMNI Example",
            """
import sopran as spn

time = spn.day("2008-05-01")
data = spn.omni.load(time)
data.to_dataframe()
spn.omni.pressure.plot(time)
spn.omni.hro.velocity.load(time)
""",
        )

    def schema(self) -> InstrumentSchema:
        return OMNI_HOURLY_SCHEMA

    def endpoints(self) -> dict[str, OmniVariable | OmniHroVariable]:
        """Every loadable variable, keyed by attribute path (``"hro.velocity"``)."""

        endpoints: dict[str, OmniVariable | OmniHroVariable] = {
            name: getattr(self, name) for name in HOURLY_ENDPOINTS
        }
        for product in HRO_PRODUCTS:
            source: OmniHighResolution = getattr(self, product)
            endpoints.update(
                (f"{product}.{name}", endpoint) for name, endpoint in source.endpoints().items()
            )
        return endpoints

    def variable(self, name: str) -> OmniVariable:
        if name not in _COLUMNS and name != "magnetic_field":
            raise KeyError(name)
        return OmniVariable(self, name)

    def plan(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        """Yearly files a ``load()`` over ``time`` reads and where they are now (no network)."""

        return self._plan(time, stop, download=download, dataset_id="omni.hourly")

    def load(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> OmniData:
        """Every hourly variable over ``time`` (``[start, stop)`` on the hour labels).

        Years without a file give no rows and are listed in ``availability``;
        ``missing="warn"`` warns and ``missing="error"`` raises for them.
        """

        return self._load(time, stop, download=download, missing=missing, label="omni.hourly")

    def at(
        self,
        times: Iterable[object],
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> pd.DataFrame:
        """Match containing UTC hours, without interpolation or filling missing hours."""
        targets = cast(list[Any], list(times))
        index = pd.DatetimeIndex(pd.to_datetime(targets, utc=True, format="mixed"), name="time")
        if index.hasnans:
            raise ValueError("OMNI target times cannot contain NaT")
        if index.empty:
            result = pd.DataFrame(index=index, columns=list(_COLUMNS), dtype=float)
            result["source_time"] = pd.Series(index=index, dtype="datetime64[ns, UTC]")
            result.attrs.update(_frame_attrs())
            result.attrs.pop("interval")
            return result
        hours = index.floor("h")
        data = self.load(
            period(
                hours.min().to_pydatetime(), (hours.max() + pd.Timedelta(hours=1)).to_pydatetime()
            ),
            download=download,
            missing=missing,
        )
        source = data.to_dataframe()
        frame = source.reindex(hours)
        frame.index = index
        frame["source_time"] = hours.where(hours.isin(source.index))
        return frame

    def _policy(self, download: DownloadMode | None) -> DownloadMode:
        return self.download if download is None else resolve_download_mode(download)

    def _plan(
        self,
        time: object | None,
        stop: object | None,
        *,
        download: DownloadMode | None,
        dataset_id: str,
    ) -> LoadPlan:
        interval = time_range(time if time is not None else self.time, stop, label=dataset_id)
        planned: list[PlannedFile] = []
        for year in _years(interval):
            relative = hourly_provider_path(year)
            if year < FIRST_YEAR:
                planned.append(
                    PlannedFile(
                        provider_path=relative,
                        status="unavailable",
                        raw_path=self.files.raw_relative(relative),
                        time=year_range(year),
                        note=f"OMNI2 hourly files start in {FIRST_YEAR}",
                    )
                )
            else:
                planned.append(self.files.planned(relative, time=year_range(year)))
        return LoadPlan(
            dataset_id=dataset_id,
            time=interval,
            files=tuple(planned),
            parameters={"product": "omni2_hourly", "resolution_seconds": RESOLUTION_SECONDS},
            download=self._policy(download),
        )

    def _load(
        self,
        time: object | None,
        stop: object | None,
        *,
        download: DownloadMode | None,
        missing: MissingMode,
        label: str,
    ) -> OmniData:
        import xarray as xr

        validate_missing_mode(missing)
        interval = time_range(time if time is not None else self.time, stop, label=label)
        policy = self._policy(download)
        frames: list[pd.DataFrame] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        for year in _years(interval):
            relative = hourly_provider_path(year)
            if year < FIRST_YEAR:
                units.append(
                    MissingUnit(
                        year_range(year),
                        "outside_coverage",
                        relative,
                        detail=f"OMNI2 hourly files start in {FIRST_YEAR}",
                    )
                )
                continue
            path, frame, unit = self._year(year, policy)
            if unit is not None:
                units.append(unit)
            if path is None or frame is None:
                continue
            files.append(path)
            window = intersection(year_range(year), interval)
            selected = _select(frame, interval)
            frames.append(selected)
            if selected.empty and window is not None:
                units.append(MissingUnit(window, "no_records", relative))
        frame = pd.concat(frames) if frames else _empty_frame()
        times = pd.DatetimeIndex(frame.index).tz_localize(None).to_numpy(dtype="datetime64[ns]")
        arrays = {}
        for name, (_, _, units_text, coord_frame, _) in _COLUMNS.items():
            attrs = dict(units=units_text, long_name=f"OMNI {name.replace('_', ' ')}")
            if coord_frame is not None:
                attrs["frame"] = coord_frame
            arrays[name] = xr.DataArray(
                frame[name].to_numpy(dtype=float), dims="time", coords=dict(time=times), attrs=attrs
            )
        arrays["magnetic_field"] = xr.DataArray(
            frame[["bx_gse", "by_gse", "bz_gse"]].to_numpy(dtype=float),
            dims=("time", "component"),
            coords=dict(time=times, component=["x", "y", "z"]),
            attrs=dict(units="nT", frame="GSE", long_name="OMNI mean magnetic field (GSE)"),
        )
        dataset = xr.Dataset(
            arrays,
            attrs=dict(
                documentation=DOCUMENTATION,
                resolution_seconds=RESOLUTION_SECONDS,
                time_scale="UTC",
                time_reference="interval_start",
                interval="[time, time + 1 hour)",
                source_files=[str(p) for p in files],
                context="near_earth_hourly_proxy_not_local_lunar_measurement",
            ),
        )
        availability = Availability(interval, tuple(units))
        availability.report(missing, label=f"{label} (OMNI2 hourly)")
        return OmniData(interval, tuple(files), dataset, availability)

    def _year(
        self, year: int, policy: DownloadMode
    ) -> tuple[Path | None, pd.DataFrame | None, MissingUnit | None]:
        """The year's file and table, retrieving per ``policy``, or why it is absent."""

        checked: list[pd.DataFrame] = []

        def check(temporary: Path) -> None:
            frame = read_omni_hourly(temporary)
            _check_year(frame, year)
            checked.append(frame)

        try:
            result = self.files.resolve(hourly_provider_path(year), download=policy, check=check)
        except DownloadError as exc:
            raise DownloadError(f"omni.hourly {year}: {exc}") from exc
        if result.path is None:
            return None, None, result.missing_unit(year_range(year))
        if checked:
            frame = checked[-1]
        else:
            frame = read_omni_hourly(result.path)
            _check_year(frame, year)
        frame.attrs["source"] = str(result.path)
        return result.path, frame, None


def _years(interval: TimeRange) -> range:
    final = (pd.Timestamp(interval.stop) - pd.Timedelta(microseconds=1)).year
    return range(interval.start.year, final + 1)


def _select(frame: pd.DataFrame, interval: TimeRange) -> pd.DataFrame:
    return frame.loc[(frame.index >= interval.start) & (frame.index < interval.stop)]


def _check_year(frame: pd.DataFrame, year: int) -> None:
    if not (pd.DatetimeIndex(frame.index).year == year).all():
        raise ValueError(f"OMNI file contains records outside expected year {year}")


__all__ = [
    "BASE_URL",
    "DOCUMENTATION",
    "FIRST_YEAR",
    "HOURLY_ENDPOINTS",
    "OMNI_HOURLY_SCHEMA",
    "Omni",
    "OmniData",
    "OmniVariable",
    "read_omni_hourly",
]
