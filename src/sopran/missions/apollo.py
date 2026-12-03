"""Apollo 12 SWS and Apollo 14 CPLEE restored daily products."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError
from sopran.core.pds4 import Pds4TableSource, read_pds4_table
from sopran.core.sources import register_source
from sopran.core.store import Store

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.core.view import View

_BASE = "https://pds-geosciences.wustl.edu/lunar/"
_ENERGY_COLUMNS = {
    f"{species}_flux_{analyzer}" for species in ("E", "P") for analyzer in ("A", "B")
}
_SUPPORT = "apollo14_cplee_support_data.xml"


@dataclass(frozen=True)
class ApolloDailyTable:
    source: Pds4TableSource
    instrument: Literal["sws", "cplee"]
    time: TimeRange | None

    def _selection(self, time: TimeRange | None) -> TimeRange:
        result = time or self.time
        if result is None:
            raise ValueError("Apollo requires a TimeRange or a View with a time selection")
        return result

    def _path(self, day: str) -> str:
        date = day.replace("-", "")
        if self.instrument == "sws":
            return f"apollo12_sws_28s_{date}.xml"
        return f"{date[:4]}/apollo14_cplee_{date}.xml"

    def plan(self, time: TimeRange | None = None) -> tuple[str, ...]:
        return tuple(self.source.plan(self._path(d)) for d in self._selection(time).days())

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: Literal["empty", "error"] = "empty",
    ) -> tuple[xr.Dataset, ...]:
        """Return one native table per available day, cropped to the selected UTC interval."""

        if missing not in {"empty", "error"}:
            raise ValueError("missing must be 'empty' or 'error'")
        selected = self._selection(time)
        days = []
        energies = None
        for day in selected.days():
            try:
                data = self.source.load(self._path(day), download=download, time=selected)
            except DatasetNotFoundError:
                if missing == "error":
                    raise
                continue
            if self.instrument == "cplee" and energies is None:
                source = Pds4TableSource(
                    self.source.files, self.source.directory, self.source.download
                )
                energies = source.load(_SUPPORT, download=download)
            days.append(self._with_site(data, energies))
        return tuple(days)

    def read_product(
        self,
        label: Path | str,
        *,
        time: TimeRange | None = None,
        energy_label: Path | str | None = None,
    ) -> xr.Dataset:
        energies = read_pds4_table(energy_label) if energy_label is not None else None
        return self._with_site(self.source.read_product(label, time=time), energies)

    def _with_site(self, data: xr.Dataset, energies: xr.Dataset | None) -> xr.Dataset:
        if self.instrument == "sws":
            lat, lon = -3.0098, 336.5751
        else:
            lat, lon = -3.64419, 342.52232
            # Channel order is defined by the CPLEE table and depends on analyzer
            # and mode. Preserve the native channel and mode_step together.
            renames = {
                data[name].dims[1]: "energy_channel"
                for name in _ENERGY_COLUMNS
                if name in data and data[name].ndim == 2
            }
            if renames:
                data = data.rename_dims(renames)
                data = data.assign_coords(
                    energy_channel=np.arange(1, data.sizes["energy_channel"] + 1)
                )
                if energies is not None:
                    for species, analyzer in (("E", "A"), ("E", "B"), ("P", "A"), ("P", "B")):
                        suffix = species + analyzer
                        values = energies[f"Energy_{suffix}"].values.reshape(-1)
                        name = f"energy_{suffix.lower()}"
                        data = data.assign_coords(
                            {name: ("energy_channel", values, {"units": "eV"})}
                        )
                    data.attrs["source_files"] += energies.attrs["source_files"]
        return data.assign_coords(
            site_latitude=((), lat, {"units": "deg", "frame": "MOON_ME"}),
            site_longitude=((), lon, {"units": "deg", "frame": "MOON_ME", "positive": "east"}),
        )


class Apollo:
    """Restored ALSEP solar wind and charged-particle measurements."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        files = ArchiveFiles(store or Store(), "apollo", "pds-geosciences", _BASE)
        policy = resolve_download_mode(download)
        self.sws = ApolloDailyTable(
            Pds4TableSource(
                files,
                "urn-nasa-pds-a12sws_solar_wind_28s_1hr/data/apollo12_sws_28s/",
                policy,
                "EPOCH",
            ),
            "sws",
            time,
        )
        self.cplee = ApolloDailyTable(
            Pds4TableSource(files, "urn-nasa-pds-a14cplee/data/", policy, "Epoch"), "cplee", time
        )

    @classmethod
    def from_view(cls, view: View) -> Apollo:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )


register_source("apollo", "sopran.missions.apollo:Apollo.from_view")
