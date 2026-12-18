"""NASA OMNI high-resolution (HRO) 1- and 5-minute data from monthly CDAWeb CDF files.

The high-resolution products carry the solar-wind velocity vector in GSE, which
the hourly OMNI2 text files do not. SOPRAN keeps the CDF values as published:
velocities are time-shifted to the bow-shock nose and the GSE ``Vy`` component
already has the mean Earth orbital aberration removed by NASA (see
:data:`OMNI_ABERRATION_CORRECTION_KM_S`).

``hro`` uses the Wind/SWE key-parameter plasma data; ``hro2`` uses the definitive
Wind/SWE data instead, with somewhat shorter coverage. Both share one CDF layout.
Files are stored at ``raw/omni/nasa-spdf/omni_cdaweb/<directory>/<year>/``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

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
from sopran.core.errors import BackendError, DownloadError
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange, month

from ._common import (
    SPDF_OMNI_URL,
    example_page,
    guide_page,
    hro_filename,
    hro_provider_path,
    intersection,
    omni_files,
    time_range,
)

if TYPE_CHECKING:
    import xarray as xr

CDAWEB_OMNI_URL = SPDF_OMNI_URL + "omni_cdaweb/"
DOCUMENTATION = "https://omniweb.gsfc.nasa.gov/html/omni_min_data.html"
RESOLUTION_SECONDS = 300
HroProduct = Literal["hro", "hro2"]
HroResolution = Literal["1min", "5min"]
_RESOLUTION_SECONDS: dict[str, int] = {"1min": 60, "5min": 300}
_PRODUCTS = ("hro", "hro2")
#: First year of each product in the CDAWeb archive (first year directory).
FIRST_YEAR: dict[str, int] = {"hro": 1981, "hro2": 1995}
EARTH_RADIUS_KM = 6371.2
#: NASA removes the mean Earth orbital aberration from the published GSE ``Vy``.
#: Add this vector once to recover the geocentric flow direction (HRO documentation, Appendix 4).
OMNI_ABERRATION_CORRECTION_KM_S = (0.0, 29.8, 0.0)

# CDF variable -> (SOPRAN name, units, frame)
_VARIABLES: dict[str, tuple[str, str, str | None]] = {
    "Vx": ("vx_gse", "km/s", "GSE"),
    "Vy": ("vy_gse", "km/s", "GSE"),
    "Vz": ("vz_gse", "km/s", "GSE"),
    "flow_speed": ("speed", "km/s", None),
    "proton_density": ("density", "cm^-3", None),
    "T": ("temperature", "K", None),
    "Pressure": ("pressure", "nPa", None),
    "F": ("b_magnitude", "nT", None),
    "BX_GSE": ("bx_gse", "nT", "GSE"),
    "BY_GSE": ("by_gse", "nT", "GSE"),
    "BZ_GSE": ("bz_gse", "nT", "GSE"),
    "BY_GSM": ("by_gsm", "nT", "GSM"),
    "BZ_GSM": ("bz_gsm", "nT", "GSM"),
    "E": ("electric_field", "mV/m", None),
    "Beta": ("beta", "1", None),
    "Mach_num": ("alfven_mach", "1", None),
    "Mgs_mach_num": ("magnetosonic_mach", "1", None),
    "Timeshift": ("timeshift", "s", None),
    "BSN_x": ("bsn_x", "Re", "GSE"),
    "x": ("spacecraft_x", "Re", "GSE"),
    "SYM_H": ("sym_h", "nT", None),
    "AE_INDEX": ("ae", "nT", None),
}
#: Variables exposed as endpoints of each high-resolution product.
_ENDPOINTS: dict[str, tuple[tuple[str, ...], str, str | None, str]] = {
    "velocity": (
        ("time", "component"),
        "km/s",
        "GSE",
        "Solar-wind bulk velocity vector at the bow-shock nose; NASA removes the mean "
        "Earth aberration from Vy",
    ),
    "magnetic_field": (
        ("time", "component"),
        "nT",
        "GSE",
        "Mean interplanetary magnetic field vector",
    ),
    "speed": (("time",), "km/s", None, "Flow speed"),
    "density": (("time",), "cm^-3", None, "Proton density"),
    "pressure": (("time",), "nPa", None, "Flow pressure"),
    "timeshift": (
        ("time",),
        "s",
        None,
        "Shift applied by NASA from the observing spacecraft to the bow-shock nose",
    ),
    "bsn_x": (
        ("time",),
        "Re",
        "GSE",
        "Bow-shock nose x position used for the NASA time shift",
    ),
}


def _hro_variable(
    name: str,
    dims: tuple[str, ...],
    units: str | None,
    frame: str | None,
    description: str,
    resolution_seconds: int,
) -> VariableSchema:
    # The HRO master CDFs state "Time stamps are for the beginning of each data
    # averaging time bin" (BIN_LOCATION 0.0); Time_resolution is 1 or 5 minutes.
    return VariableSchema(
        name=name,
        dims=dims,
        units=units,
        dtype="float64",
        frame=frame,
        description=description,
        time_scale="UTC",
        time_reference="interval_start",
        integration_seconds=float(resolution_seconds),
    )


def hro_schema(directory: str) -> InstrumentSchema:
    """Schema of the endpoints of one product directory, such as ``hro_1min``."""

    seconds = _RESOLUTION_SECONDS[directory.rsplit("_", 1)[-1]]
    return InstrumentSchema(
        mission="omni",
        instrument=directory,
        variables=tuple(
            _hro_variable(name, dims, units, frame, description, seconds)
            for name, (dims, units, frame, description) in _ENDPOINTS.items()
        ),
    )


OMNI_HRO_SCHEMA = hro_schema("hro_5min")

_GUIDE = {
    "ja": """# OMNI HRO・HRO2（1分値・5分値）

CDAWebの月別CDF（`omni_cdaweb/<ディレクトリ>/YYYY/`）から、bow shock noseへ時間シフトした
1分値・5分値を読みます。1時間値に無い太陽風速度ベクトル`velocity`（GSE、km/s）を含みます。
時刻は各平均区間の開始（UTC）です。HROのプラズマはWind/SWEのkey parameter、HRO2は確定値です。
公開値の$V_y$は地球公転の収差を除いた値です（`OMNI_ABERRATION_CORRECTION_KM_S`）。

詳しくは公開ドキュメントを見てください：{url}
""",
    "en": """# OMNI HRO and HRO2 (1- and 5-minute)

SOPRAN reads the 1- and 5-minute values time-shifted to the bow-shock nose from the monthly
CDAWeb CDF files (`omni_cdaweb/<directory>/YYYY/`). They carry the solar wind velocity vector
`velocity` (GSE, km/s) that the hourly files lack. Times mark the start of each averaging
interval (UTC). HRO plasma comes from Wind/SWE key parameters, HRO2 from definitive data. The
published $V_y$ has the Earth's orbital aberration removed (`OMNI_ABERRATION_CORRECTION_KM_S`).

See the public documentation for details: {url}
""",
}


def read_omni_hro(
    path: Path | str, *, resolution_seconds: int = RESOLUTION_SECONDS
) -> pd.DataFrame:
    """Read one monthly HRO or HRO2 CDF with ``cdflib``; fill values become NaN."""

    try:
        import cdflib
    except ImportError as exc:
        raise BackendError(
            "cdflib is required to read OMNI HRO CDF files. "
            'Install it with: pip install "sopran[kaguya]"'
        ) from exc
    cdf = cdflib.CDF(str(path))
    arrays: dict[str, np.ndarray] = {}
    fills: dict[str, float | None] = {}
    for name in ("Epoch", *_VARIABLES):
        arrays[name] = np.asarray(cdf.varget(name))
        attributes = cdf.varattsget(name)
        fill = attributes.get("FILLVAL") if isinstance(attributes, Mapping) else None
        fills[name] = None if fill is None else float(np.asarray(fill).reshape(-1)[0])
    epoch = cdflib.cdfepoch.unixtime(arrays["Epoch"])
    frame = read_omni_hro_arrays(
        np.asarray(epoch, dtype=float), arrays, fills, resolution_seconds=resolution_seconds
    )
    frame.attrs["source"] = str(path)
    return frame


def _frame_attrs(resolution_seconds: int) -> dict[str, Any]:
    return {
        "documentation": DOCUMENTATION,
        "resolution_seconds": resolution_seconds,
        "context": (
            f"bow_shock_nose_{resolution_seconds // 60}min_proxy_not_local_lunar_measurement"
        ),
        "aberration": "NASA removed the mean Earth aberration from vy_gse",
        "units": {name: units for name, units, _ in _VARIABLES.values()},
    }


def read_omni_hro_arrays(
    unix_time: np.ndarray,
    arrays: Mapping[str, np.ndarray],
    fills: Mapping[str, float | None] | None = None,
    *,
    resolution_seconds: int = RESOLUTION_SECONDS,
) -> pd.DataFrame:
    """Build the HRO table from decoded CDF arrays (one row per sample)."""

    times = np.asarray(unix_time, dtype=float)
    if times.ndim != 1 or not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0.0):
        raise ValueError("OMNI HRO epochs must be finite and strictly increasing")
    index = pd.DatetimeIndex(pd.to_datetime(times, unit="s", utc=True), name="time")
    result = pd.DataFrame(index=index)
    for cdf_name, (name, _, _) in _VARIABLES.items():
        if cdf_name not in arrays:
            raise ValueError(f"OMNI HRO arrays are missing {cdf_name}")
        values = np.asarray(arrays[cdf_name], dtype=float).reshape(-1)
        if values.size != times.size:
            raise ValueError(f"OMNI HRO variable {cdf_name} does not match the epoch length")
        fill = None if fills is None else fills.get(cdf_name)
        if fill is not None and isfinite(fill):
            values = np.where(
                np.isclose(values, fill, rtol=0.0, atol=abs(fill) * 1e-6 + 1e-9), np.nan, values
            )
        result[name] = values
    result.attrs.update(_frame_attrs(resolution_seconds))
    return result


def _empty_frame(resolution_seconds: int) -> pd.DataFrame:
    index = pd.DatetimeIndex([], tz="UTC", name="time")
    columns = {name: pd.Series(dtype=float) for name, _, _ in _VARIABLES.values()}
    frame = pd.DataFrame(columns, index=index)
    frame.attrs.update(_frame_attrs(resolution_seconds))
    return frame


@dataclass(frozen=True)
class OmniHroData:
    """Loaded HRO or HRO2 data for one time range.

    ``availability`` lists the monthly files without data for the interval and why.
    """

    time: TimeRange
    files: tuple[Path, ...]
    frame: pd.DataFrame
    dataset: str = "omni.hro"
    availability: Availability | None = None

    @property
    def resolution_seconds(self) -> int:
        return int(self.frame.attrs.get("resolution_seconds", RESOLUTION_SECONDS))

    @property
    def missing(self) -> tuple[MissingUnit, ...]:
        return () if self.availability is None else self.availability.missing

    def to_dataframe(self) -> pd.DataFrame:
        return self.frame

    def to_xarray(self) -> xr.Dataset:
        import xarray as xr

        times = (
            pd.DatetimeIndex(self.frame.index).tz_localize(None).to_numpy(dtype="datetime64[ns]")
        )
        arrays: dict[str, Any] = {}
        for name, units, frame in _VARIABLES.values():
            attrs: dict[str, Any] = dict(
                units=units, long_name=f"OMNI HRO {name.replace('_', ' ')}"
            )
            if frame is not None:
                attrs["frame"] = frame
            arrays[name] = xr.DataArray(
                self.frame[name].to_numpy(dtype=float),
                dims="time",
                coords=dict(time=times),
                attrs=attrs,
            )
        component = ["x", "y", "z"]
        arrays["velocity"] = xr.DataArray(
            self.frame[["vx_gse", "vy_gse", "vz_gse"]].to_numpy(dtype=float),
            dims=("time", "component"),
            coords=dict(time=times, component=component),
            attrs=dict(units="km/s", frame="GSE", long_name="OMNI HRO solar-wind velocity (GSE)"),
        )
        arrays["magnetic_field"] = xr.DataArray(
            self.frame[["bx_gse", "by_gse", "bz_gse"]].to_numpy(dtype=float),
            dims=("time", "component"),
            coords=dict(time=times, component=component),
            attrs=dict(units="nT", frame="GSE", long_name="OMNI HRO magnetic field (GSE)"),
        )
        return xr.Dataset(
            arrays,
            attrs=dict(
                documentation=DOCUMENTATION,
                product=self.dataset,
                resolution_seconds=self.resolution_seconds,
                time_scale="UTC",
                time_reference="interval_start",
                source_files=[str(p) for p in self.files],
                context=self.frame.attrs.get("context"),
                aberration=self.frame.attrs.get("aberration"),
            ),
        )

    @property
    def velocity(self) -> SopranArray:
        return self._array("velocity")

    @property
    def magnetic_field(self) -> SopranArray:
        return self._array("magnetic_field")

    def __getitem__(self, name: str) -> SopranArray:
        return self._array(name)

    def _array(self, name: str) -> SopranArray:
        array = self.to_xarray()[name]
        units: str | None
        if name in _ENDPOINTS:
            dims, units, frame, description = _ENDPOINTS[name]
        else:
            dims = tuple(str(dim) for dim in array.dims)
            units = array.attrs.get("units")
            frame = array.attrs.get("frame")
            description = str(array.attrs.get("long_name", ""))
        schema = _hro_variable(name, dims, units, frame, description, self.resolution_seconds)
        return SopranArray(
            name=f"{self.dataset}.{name}",
            time=self.time,
            schema=schema,
            files=self.files,
            xr=array,
            availability=self.availability,
        )

    def at(
        self,
        times: Iterable[object],
        *,
        tolerance_seconds: float | None = None,
        columns: tuple[str, ...] = ("vx_gse", "vy_gse", "vz_gse", "speed", "density", "pressure"),
    ) -> pd.DataFrame:
        """Nearest sample for each time, without interpolation.

        Rows farther than ``tolerance_seconds`` (default: two sample intervals)
        from any sample are NaN. The matched sample time is ``source_time`` and
        the signed offset is ``dt_seconds`` (target minus source).
        """

        if tolerance_seconds is None:
            tolerance_seconds = 2.0 * self.resolution_seconds

        targets = pd.DatetimeIndex(pd.to_datetime(list(cast(Any, times)), utc=True, format="mixed"))
        if targets.hasnans:
            raise ValueError("target times cannot contain NaT")
        source = pd.DatetimeIndex(self.frame.index)
        target_unix = _unix_seconds(targets)
        source_unix = _unix_seconds(source)
        out = pd.DataFrame(index=pd.DatetimeIndex(targets, name="time"))
        if source_unix.size == 0:
            for column in columns:
                out[column] = np.nan
            out["source_time"] = pd.NaT
            out["dt_seconds"] = np.nan
            return out
        position = np.searchsorted(source_unix, target_unix)
        left = np.clip(position - 1, 0, source_unix.size - 1)
        right = np.clip(position, 0, source_unix.size - 1)
        choose_right = np.abs(source_unix[right] - target_unix) < np.abs(
            source_unix[left] - target_unix
        )
        nearest = np.where(choose_right, right, left)
        offset = target_unix - source_unix[nearest]
        matched = np.abs(offset) <= tolerance_seconds
        for column in columns:
            values = self.frame[column].to_numpy(dtype=float)[nearest]
            out[column] = np.where(matched, values, np.nan)
        out["source_time"] = pd.Series(source[nearest], index=out.index).where(matched)
        out["dt_seconds"] = np.where(matched, offset, np.nan)
        return out


@dataclass(frozen=True)
class OmniHroVariable:
    """One variable of a high-resolution product: ``plan()`` and ``load()`` over a time range."""

    source: OmniHighResolution
    name: str

    @property
    def dataset_id(self) -> str:
        return f"{self.source.dataset}.{self.name}"

    def schema(self) -> VariableSchema:
        return self.source.schema().variable(self.name)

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
                f"source: NASA SPDF CDAWeb {self.source.directory} monthly CDF files",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.source.guide(language=language)

    def example(self) -> GuidePage:
        attribute = self.source.dataset.removeprefix("omni.")
        return example_page(
            f"OMNI {attribute} {self.name} Example",
            f"""
import sopran as spn

view = spn.view(time=spn.period("2008-04-01", "2008-04-03"))
print(view.omni.{attribute}.{self.name}.plan())
data = view.omni.{attribute}.{self.name}.load(missing="warn")
data.plot()
""",
        )

    def plan(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        return self.source._plan(time, stop, download=download, dataset_id=self.dataset_id)

    def load(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> SopranArray:
        data = self.source._load(
            time, stop, download=download, missing=missing, label=self.dataset_id
        )
        return data[self.name]


class OmniHighResolution:
    """OMNI HRO/HRO2 1- or 5-minute access with Store caching of the monthly CDF files."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
        timeout_seconds: float = 120.0,
        resolution: HroResolution = "5min",
        product: HroProduct = "hro",
    ) -> None:
        if resolution not in _RESOLUTION_SECONDS:
            raise ValueError("resolution must be '1min' or '5min'")
        if product not in _PRODUCTS:
            raise ValueError("product must be 'hro' or 'hro2'")
        self.resolution = resolution
        self.product = product
        self.store = store or Store()
        self.files = omni_files(self.store, timeout_seconds=timeout_seconds)
        self.download = resolve_download_mode(download)
        self.time = time
        self.timeout_seconds = timeout_seconds
        self._schema = hro_schema(self.directory)
        self.velocity: OmniHroVariable = OmniHroVariable(self, "velocity")
        self.magnetic_field: OmniHroVariable = OmniHroVariable(self, "magnetic_field")
        self.speed: OmniHroVariable = OmniHroVariable(self, "speed")
        self.density: OmniHroVariable = OmniHroVariable(self, "density")
        self.pressure: OmniHroVariable = OmniHroVariable(self, "pressure")
        self.timeshift: OmniHroVariable = OmniHroVariable(self, "timeshift")
        self.bsn_x: OmniHroVariable = OmniHroVariable(self, "bsn_x")

    @property
    def directory(self) -> str:
        """CDAWeb directory name, such as ``hro_5min`` or ``hro2_1min``."""

        return f"{self.product}_{self.resolution}"

    @property
    def dataset(self) -> str:
        """Dataset ID: the attribute path below ``spn.omni`` (``omni.hro``, ``omni.hro2_1min``)."""

        if self.resolution == "5min":
            return f"omni.{self.product}"
        return f"omni.{self.directory}"

    def schema(self) -> InstrumentSchema:
        return self._schema

    def endpoints(self) -> dict[str, OmniHroVariable]:
        return {variable.name: getattr(self, variable.name) for variable in self._schema.variables}

    def info(self) -> InfoPage:
        plasma = "definitive" if self.product == "hro2" else "key-parameter"
        return InfoPage(
            title=self.dataset,
            lines=(
                f"resolution: {self.resolution}, values time-shifted to the bow-shock nose",
                f"plasma: Wind/SWE {plasma} data",
                f"coverage: from {FIRST_YEAR[self.product]}",
                *(
                    f"{variable.name}: {variable.description}"
                    for variable in self._schema.variables
                ),
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        title = f"OMNI {self.product.upper()} {self.resolution}"
        return guide_page(title, language, _GUIDE).with_schema(self._schema)

    def example(self) -> GuidePage:
        attribute = self.dataset.removeprefix("omni.")
        return example_page(
            f"OMNI {attribute} Example",
            f"""
import sopran as spn

time = spn.period("2008-04-01", "2008-04-03")
hro = spn.omni.{attribute}.load(time)
hro.to_dataframe()
hro.velocity                      # SopranArray (time, component) in GSE
hro.at(["2008-04-02T08:34:00Z"])  # nearest sample, no interpolation
""",
        )

    def remote_url(self, year: int, month: int) -> str:
        return hro_remote_url(self.directory, year, month)

    def plan(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
    ) -> LoadPlan:
        """Monthly files a ``load()`` over ``time`` reads and where they are now (no network)."""

        return self._plan(time, stop, download=download, dataset_id=self.dataset)

    def load(
        self,
        time: object | None = None,
        stop: object | None = None,
        *,
        download: DownloadMode | None = None,
        missing: MissingMode = "empty",
    ) -> OmniHroData:
        """Every variable over ``time``; months without a file are listed in ``availability``."""

        return self._load(time, stop, download=download, missing=missing, label=self.dataset)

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
        first = FIRST_YEAR[self.product]
        planned: list[PlannedFile] = []
        years: set[int] = set()
        for year, number in _months(interval):
            relative = hro_provider_path(self.directory, year, number)
            window = month(f"{year:04d}-{number:02d}")
            if year < first:
                planned.append(
                    PlannedFile(
                        provider_path=relative,
                        status="unavailable",
                        raw_path=self.files.raw_relative(relative),
                        time=window,
                        note=f"{self.directory} files start in {first}",
                    )
                )
                continue
            years.add(year)
            planned.append(self.files.planned(relative, time=window))
        return LoadPlan(
            dataset_id=dataset_id,
            time=interval,
            files=tuple(planned),
            parameters={
                "product": self.product,
                "resolution": self.resolution,
                "resolution_seconds": _RESOLUTION_SECONDS[self.resolution],
            },
            download=self._policy(download),
            remote_directories=tuple(
                f"{CDAWEB_OMNI_URL}{self.directory}/{year:04d}/" for year in sorted(years)
            ),
        )

    def _load(
        self,
        time: object | None,
        stop: object | None,
        *,
        download: DownloadMode | None,
        missing: MissingMode,
        label: str,
    ) -> OmniHroData:
        validate_missing_mode(missing)
        interval = time_range(time if time is not None else self.time, stop, label=label)
        policy = self._policy(download)
        first = FIRST_YEAR[self.product]
        frames: list[pd.DataFrame] = []
        files: list[Path] = []
        units: list[MissingUnit] = []
        for year, number in _months(interval):
            relative = hro_provider_path(self.directory, year, number)
            window = month(f"{year:04d}-{number:02d}")
            if year < first:
                units.append(
                    MissingUnit(
                        window,
                        "outside_coverage",
                        relative,
                        detail=f"{self.directory} files start in {first}",
                    )
                )
                continue
            path, frame, unit = self._month(year, number, policy)
            if unit is not None:
                units.append(unit)
            if path is None or frame is None:
                continue
            files.append(path)
            selected = frame.loc[(frame.index >= interval.start) & (frame.index < interval.stop)]
            frames.append(selected)
            overlap = intersection(window, interval)
            if selected.empty and overlap is not None:
                units.append(MissingUnit(overlap, "no_records", relative))
        seconds = _RESOLUTION_SECONDS[self.resolution]
        frame = pd.concat(frames) if frames else _empty_frame(seconds)
        frame.attrs.update(_frame_attrs(seconds))
        availability = Availability(interval, tuple(units))
        availability.report(missing, label=f"{label} ({self.directory})")
        return OmniHroData(interval, tuple(files), frame, self.dataset, availability)

    def _read(self, path: Path) -> pd.DataFrame:
        return read_omni_hro(path, resolution_seconds=_RESOLUTION_SECONDS[self.resolution])

    def _month(
        self, year: int, number: int, policy: DownloadMode
    ) -> tuple[Path | None, pd.DataFrame | None, MissingUnit | None]:
        """The month's file and table, retrieving per ``policy``, or why it is absent."""

        checked: list[pd.DataFrame] = []

        def check(temporary: Path) -> None:
            checked.append(self._read(temporary))

        relative = hro_provider_path(self.directory, year, number)
        try:
            result = self.files.resolve(relative, download=policy, check=check)
        except DownloadError as exc:
            raise DownloadError(f"{self.dataset} {year:04d}-{number:02d}: {exc}") from exc
        if result.path is None:
            return None, None, result.missing_unit(month(f"{year:04d}-{number:02d}"))
        frame = checked[-1] if checked else self._read(result.path)
        frame.attrs["source"] = str(result.path)
        return result.path, frame, None


def hro_remote_url(directory: str, year: int, month: int) -> str:
    return f"{CDAWEB_OMNI_URL}{directory}/{year:04d}/{hro_filename(directory, year, month)}"


def _unix_seconds(index: pd.DatetimeIndex) -> np.ndarray:
    naive = index.tz_convert(None) if index.tz is not None else index
    return np.asarray(naive.to_numpy(dtype="datetime64[ns]").astype("int64").astype(float) / 1e9)


def _months(interval: TimeRange) -> list[tuple[int, int]]:
    start = pd.Timestamp(interval.start)
    final = pd.Timestamp(interval.stop) - pd.Timedelta(microseconds=1)
    months: list[tuple[int, int]] = []
    year, number = start.year, start.month
    while (year, number) <= (final.year, final.month):
        months.append((year, number))
        number += 1
        if number > 12:
            number = 1
            year += 1
    return months


__all__ = [
    "CDAWEB_OMNI_URL",
    "EARTH_RADIUS_KM",
    "FIRST_YEAR",
    "OMNI_ABERRATION_CORRECTION_KM_S",
    "OMNI_HRO_SCHEMA",
    "OmniHighResolution",
    "OmniHroData",
    "OmniHroVariable",
    "hro_filename",
    "hro_remote_url",
    "hro_schema",
    "read_omni_hro",
    "read_omni_hro_arrays",
]
