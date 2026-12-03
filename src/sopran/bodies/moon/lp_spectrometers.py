"""Lunar Prospector composition and neutron counting-rate maps."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.pages import ProductDocumentation
from sopran.core.pds4 import Pds4TableSource
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.maps.raster import RasterLayer

if TYPE_CHECKING:
    from .api import Moon

_BASE = "https://pds-geosciences.wustl.edu/"
_GRS = "lunar/lp-l-grs-5-elem-abundance-v1/lp_9001/data/"
_NS = "missions/lunarp/reduced/"
_NEUTRON = {"thermal": "therms", "epithermal": "epis", "fast": "fast"}
_GRS_UNITS = {
    **dict.fromkeys(("MgO", "Al2O3", "SiO2", "CaO", "TiO2", "FeO"), "g/g"),
    **dict.fromkeys(("K", "Th", "U"), "ppm"),
}


class LpAbundanceMap(ProductDocumentation):
    title = "Lunar Prospector GRS abundance map"
    description = "Element and oxide abundances in lunar surface cells."
    docs_path = "data/moon/"
    example_code = 'raster = spn.moon.lp_abundance.load("Th")'

    def schema(self) -> InstrumentSchema:
        return InstrumentSchema("moon", "lp_abundance", tuple(
            VariableSchema(key, ("lat", "lon"), unit) for key, unit in _GRS_UNITS.items()))

    def plan(self, element: str = "Th", *, resolution_deg: Literal[2, 5, 20] = 2) -> LoadPlan:
        if element not in _GRS_UNITS or resolution_deg not in (2, 5, 20):
            raise ValueError("Invalid element or resolution for LP GRS")
        archive = ArchiveFiles(self.body.store, "moon", "pds-geosciences", _BASE)
        tables = Pds4TableSource(archive, _GRS, self.body.download)
        return LoadPlan("moon.lp_abundance",
                        files=tables.planned(f"lpgrs_high1_elem_abundance_{resolution_deg}deg.xml"),
                        parameters={"element": element, "resolution_deg": resolution_deg},
                        download=self.body.download)

    def __init__(self, body: Moon) -> None:
        self.body = body

    def load(
        self,
        element: str = "Th",
        *,
        resolution_deg: Literal[2, 5, 20] = 2,
        download: DownloadMode | None = None,
    ) -> RasterLayer:
        """Read one Lunar Prospector GRS oxide or element from the abundance table."""

        if resolution_deg not in (2, 5, 20) or element not in _GRS_UNITS:
            raise ValueError(f"Choose resolution 2, 5 or 20 and an element in {tuple(_GRS_UNITS)}")
        files = ArchiveFiles(self.body.store, "moon", "pds-geosciences", _BASE)
        tables = Pds4TableSource(files, _GRS, self.body.download)
        data = tables.load(f"lpgrs_high1_elem_abundance_{resolution_deg}deg.xml", download=download)
        # The archive's equal-area cells have latitude-dependent longitude widths.
        # Sample pixel centres on a regular display grid using the published bounds.
        lat = np.arange(-90 + resolution_deg / 2, 90, resolution_deg)
        lon = np.arange(-180 + resolution_deg / 2, 180, resolution_deg)
        name = element if element == "TiO2" else "W_" + element
        grid = np.full((lat.size, lon.size), np.nan)
        south, north = data.Southernmost_Latitude.values, data.Northernmost_Latitude.values
        west, east = data.Westernmost_Longitude.values, data.Easternmost_Longitude.values
        values = data[name].values
        for row, y in enumerate(lat):
            cells = np.flatnonzero((south <= y) & (y < north))
            cells = cells[np.argsort(east[cells])]
            index = np.searchsorted(east[cells], lon, side="right")
            valid = index < len(cells)
            columns = np.flatnonzero(valid)
            matches = cells[index[valid]]
            covered = west[matches] <= lon[columns]
            grid[row, columns[covered]] = values[matches[covered]]
        return RasterLayer(
            grid,
            lat=lat,
            lon=lon,
            lon_domain="-180_180",
            product="lp_abundance",
            variable=name,
            units=_GRS_UNITS[element],
            source="Lunar Prospector GRS",
            metadata={"resolution_deg": resolution_deg, "source_files": data.attrs["source_files"]},
        )


class LpNeutronMap(ProductDocumentation):
    title = "Lunar Prospector NS map"
    description = "Lunar neutron counting rates on a half-degree grid."
    docs_path = "data/moon/"
    example_code = 'raster = spn.moon.lp_neutrons.load("epithermal")'

    def schema(self) -> VariableSchema:
        return VariableSchema("neutron_rate", ("lat", "lon"), "counts/(32 s)")

    def plan(self, band: str = "epithermal") -> LoadPlan:
        if band not in _NEUTRON:
            raise ValueError(f"Choose a neutron band in {tuple(_NEUTRON)}")
        archive = ArchiveFiles(self.body.store, "moon", "pds-geosciences", _BASE)
        return LoadPlan("moon.lp_neutrons", files=(archive.planned(f"{_NS}{_NEUTRON[band]}.dat"),),
                        parameters={"band": band}, download=self.body.download)

    def __init__(self, body: Moon) -> None:
        self.body = body

    def load(
        self,
        band: Literal["thermal", "epithermal", "fast"] = "epithermal",
        *,
        download: DownloadMode | None = None,
    ) -> RasterLayer:
        """Read the delivered 0.5° raster of NS counting rates in counts per 32 s."""

        if band not in _NEUTRON:
            raise ValueError(f"Choose a neutron band in {tuple(_NEUTRON)}")
        files = ArchiveFiles(self.body.store, "moon", "pds-geosciences", _BASE)
        policy = self.body.download if download is None else resolve_download_mode(download)
        relative = f"{_NS}{_NEUTRON[band]}.dat"
        path = files.fetch(relative, download=policy)
        if path is None:
            raise DatasetNotFoundError(_BASE + relative)
        values = np.fromfile(path, dtype=">i2")
        if values.size != 360 * 720 or path.stat().st_size != 360 * 720 * 2:
            raise DecodeError(f"Invalid Lunar Prospector neutron map size: {path}")
        return RasterLayer(
            values.reshape(360, 720) / 10,
            lat=np.arange(-89.75, 90, 0.5),
            lon=np.arange(-179.75, 180, 0.5),
            lon_domain="-180_180",
            product="lp_neutrons",
            variable=band,
            units="counts/(32 s)",
            source="Lunar Prospector NS special products",
            path=path,
            metadata={"raster_step_deg": 0.5, "native_bin_size_km": 60},
        )
