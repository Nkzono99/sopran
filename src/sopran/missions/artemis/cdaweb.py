"""ARTEMIS (THEMIS-B/C) Level 2 CDF files from NASA SPDF/CDAWeb.

ARTEMIS P1 is THEMIS-B (``thb``) and P2 is THEMIS-C (``thc``). Daily Level 2
files live under ``themis/<probe>/l2/<instrument>/<year>/`` with a version
suffix, so the newest version for a day is chosen from the directory listing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from math import isfinite
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Literal
from urllib.error import ContentTooShortError, HTTPError
from urllib.request import urlopen

import numpy as np

from sopran.core.archive import newest_local_version, newest_version
from sopran.core.cdf import cdf_raw, cdf_values, open_cdf
from sopran.core.config import DownloadMode
from sopran.core.errors import DecodeError
from sopran.core.store import Store

if TYPE_CHECKING:
    import xarray as xr
    from cdflib import CDF

SPDF_THEMIS_URL = "https://spdf.gsfc.nasa.gov/pub/data/themis/"
PROBE_IDS = {"p1": "thb", "p2": "thc"}
EsaMode = Literal["reduced", "full", "burst"]
ESA_MODES: dict[str, str] = {"reduced": "r", "full": "f", "burst": "b"}


def _level(instrument: str) -> str:
    return "l1" if instrument == "state" else "l2"


def artemis_remote_dir(probe_id: str, instrument: str, year: int) -> str:
    return f"{SPDF_THEMIS_URL}{probe_id}/{_level(instrument)}/{instrument}/{year:04d}/"


def artemis_filename(probe_id: str, instrument: str, day: date, version: int) -> str:
    return f"{probe_id}_{_level(instrument)}_{instrument}_{day:%Y%m%d}_v{version:02d}.cdf"


def _file_pattern(probe_id: str, instrument: str, day: date) -> re.Pattern[str]:
    return re.compile(rf"{probe_id}_{_level(instrument)}_{instrument}_{day:%Y%m%d}_v(\d+)\.cdf")


@dataclass
class ArtemisFileSource:
    """Find, download, and register daily ARTEMIS Level 2 CDF files in a Store."""

    store: Store
    timeout_seconds: float = 120.0
    _listings: dict[str, tuple[str, ...]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")

    def _directory_parts(self, probe_id: str, instrument: str, year: int) -> tuple[str, ...]:
        return "artemis", "themis", probe_id, _level(instrument), instrument, f"{year:04d}"

    def local_dir(self, probe_id: str, instrument: str, year: int) -> Path:
        return self.store.raw_path(*self._directory_parts(probe_id, instrument, year))

    def file_for_day(
        self, probe_id: str, instrument: str, day: date, *, download: DownloadMode
    ) -> Path | None:
        """Return the newest local or remote file for ``day``; ``None`` when there is none."""

        pattern = _file_pattern(probe_id, instrument, day)
        if download != "always":
            parts = self._directory_parts(probe_id, instrument, day.year)
            local = newest_local_version(self.store.raw_locations(*parts), pattern)
            if local is not None:
                path = self.store.raw_input_path(*parts, local)
                if path.is_file():
                    return path
        if download == "never":
            return None
        name = newest_version(self._listing(probe_id, instrument, day.year), pattern)
        return None if name is None else self._download(probe_id, instrument, day.year, name)

    def _listing(self, probe_id: str, instrument: str, year: int) -> tuple[str, ...]:
        url = artemis_remote_dir(probe_id, instrument, year)
        if url not in self._listings:
            try:
                with urlopen(url, timeout=self.timeout_seconds) as response:
                    text = response.read().decode("utf-8", errors="replace")
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                text = ""
            names = re.findall(
                rf'href="({probe_id}_{_level(instrument)}_{instrument}_\d{{8}}_v\d+\.cdf)"', text
            )
            self._listings[url] = tuple(sorted(set(names)))
        return self._listings[url]

    def _download(self, probe_id: str, instrument: str, year: int, name: str) -> Path:
        target = self.local_dir(probe_id, instrument, year) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        url = artemis_remote_dir(probe_id, instrument, year) + name
        with NamedTemporaryFile(
            dir=target.parent, prefix=name + ".", suffix=".tmp", delete=False
        ) as handle:
            temporary = Path(handle.name)
        try:
            with (
                urlopen(url, timeout=self.timeout_seconds) as response,
                temporary.open("wb") as out,
            ):
                expected = response.headers.get("Content-Length")
                copyfileobj(response, out)
            if expected is not None and temporary.stat().st_size < int(expected):
                raise ContentTooShortError(
                    "Incomplete ARTEMIS download", (str(target), response.headers)
                )
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        self.store.register_raw_file(
            target.relative_to(self.store.raw_path()),
            mission="artemis",
            provider="nasa-spdf",
            provider_path=f"themis/{probe_id}/{_level(instrument)}/{instrument}/{year:04d}/{name}",
            download_url=url,
        )
        return target


def read_fgm_field(path: Path | str, probe_id: str) -> xr.DataArray:
    """Spin-resolution (~3 s) FGS magnetic field in GSE from one FGM Level 2 file."""

    cdf = open_cdf(path, extra="artemis")
    times = _times(cdf, f"{probe_id}_fgs_time")
    values = cdf_values(cdf, f"{probe_id}_fgs_gse", rows=times.size)
    return _vector_array(values, times, units="nT", frame="GSE", path=path)


def read_state_position(path: Path | str, probe_id: str) -> xr.DataArray:
    """SPDF state position in km from the lunar centre, in SSE coordinates."""

    cdf = open_cdf(path, extra="artemis")
    times = _times(cdf, f"{probe_id}_state_time")
    values = cdf_values(cdf, f"{probe_id}_pos_sse", rows=times.size)
    return _vector_array(values, times, units="km", frame="SSE", path=path)


def read_esa_variable(
    path: Path | str,
    probe_id: str,
    *,
    species: Literal["i", "e"],
    mode: EsaMode,
    quantity: Literal["en_eflux", "density", "velocity_gse", "data_quality"],
) -> xr.DataArray:
    """One ESA Level 2 quantity for ions (``i``) or electrons (``e``) in one mode."""

    import xarray as xr

    if mode not in ESA_MODES:
        raise ValueError("mode must be 'reduced', 'full', or 'burst'")
    prefix = f"{probe_id}_pe{species}{ESA_MODES[mode]}"
    cdf = open_cdf(path, extra="artemis")
    times = _times(cdf, f"{prefix}_time")
    values = cdf_values(cdf, f"{prefix}_{quantity}", rows=times.size)
    attrs: dict[str, Any] = {"source_file": str(path), "esa_mode": mode}
    if quantity == "velocity_gse":
        return _vector_array(values, times, units="km/s", frame="GSE", path=path, attrs=attrs)
    if quantity in {"density", "data_quality"}:
        return xr.DataArray(
            values.reshape(-1),
            dims=("time",),
            coords={"time": times},
            attrs={"units": "cm^-3" if quantity == "density" else "1", **attrs},
        )
    energy = cdf_values(cdf, f"{prefix}_en_eflux_yaxis", rows=times.size)
    bins = np.arange(values.shape[1])
    return xr.DataArray(
        values,
        dims=("time", "energy_bin"),
        coords={
            "time": times,
            "energy_bin": bins,
            "energy": (("time", "energy_bin"), energy, {"units": "eV"}),
        },
        attrs={"units": "eV/(cm^2 s sr eV)", **attrs},
    )


def _times(cdf: CDF, name: str) -> np.ndarray:
    seconds = cdf_raw(cdf, name).astype(float).reshape(-1)
    if seconds.size and not np.all(np.isfinite(seconds)):
        raise DecodeError(f"ARTEMIS time variable {name} has non-finite values")
    return (seconds * 1e9).astype("int64").astype("datetime64[ns]")


def _vector_array(
    values: np.ndarray,
    times: np.ndarray,
    *,
    units: str,
    frame: str,
    path: Path | str,
    attrs: dict[str, Any] | None = None,
) -> xr.DataArray:
    import xarray as xr

    vectors = values.reshape(-1, 3) if values.size else np.empty((0, 3))
    return xr.DataArray(
        vectors,
        dims=("time", "component"),
        coords={"time": times, "component": ["x", "y", "z"]},
        attrs={"units": units, "frame": frame, "source_file": str(path), **(attrs or {})},
    )
