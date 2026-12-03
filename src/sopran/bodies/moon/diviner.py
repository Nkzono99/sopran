"""Diviner global cumulative bolometric brightness temperature by local time."""

from __future__ import annotations

from math import floor, isfinite
from typing import TYPE_CHECKING, cast

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan
from sopran.core.store import Store
from sopran.maps import RasterLayer, Region

from .schema import MOON_SURFACE_SCHEMA

if TYPE_CHECKING:
    from sopran.core.schema import VariableSchema

    from .api import Moon

_BASE_URL = (
    "https://pds-geosciences.wustl.edu/lro/urn-nasa-pds-lro_diviner_derived1/data_derived_gcp/"
)
_SOURCE = "lro.diviner.gcp"
_DOCS = public_doc_urls("data/moon/diviner/")
_SCHEMA = MOON_SURFACE_SCHEMA.variable("surface_temperature")
_COLUMNS = ("clon", "clat", "ltim", "tbol")


class DivinerTemperature:
    """Regional bolometric brightness temperature (K) for one local-time bin."""

    def __init__(self, body: Moon) -> None:
        self.body = body

    def schema(self) -> VariableSchema:
        return _SCHEMA

    def info(self) -> InfoPage:
        return InfoPage(
            title="Moon.surface_temperature",
            lines=(
                "Diviner GCP bolometric brightness temperature (K).",
                "Use local_time_hours in [0, 24) and a Moon Region.",
                "Grid cells are 0.5 degrees, and local-time bins are 0.25 hours.",
            ),
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        url = _DOCS[language]
        return GuidePage(
            title="Diviner GCP",
            markdown=f"[Diviner GCP]({url})",
            source="LRO Diviner GCP",
            url=url,
            language=language,
            available_languages=("ja", "en"),
            urls=_DOCS,
            translations={lang: f"[Diviner GCP]({page})" for lang, page in _DOCS.items()},
        )

    def example(self) -> GuidePage:
        return GuidePage(
            title="Diviner GCP example",
            source="LRO Diviner GCP",
            markdown=(
                "```python\n"
                "region = spn.Region(lon=(60, 63), lat=(17, 19))\n"
                "spn.moon.surface_temperature.load(local_time_hours=12, region=region)\n"
                "```"
            ),
        )

    def plan(self, *, local_time_hours: float = 12, region: Region | None = None) -> LoadPlan:
        if not isfinite(local_time_hours) or not 0 <= local_time_hours < 24:
            raise ValueError("local_time_hours must be in [0, 24)")
        region = region or (self.body.view.region if self.body.view else None)
        if region is None or region.body != "moon":
            raise ValueError("Diviner GCP needs a Moon Region, either explicitly or in the View")
        if region.lon_direction != "east_positive" or region.lat_type != "planetocentric":
            raise ValueError("Diviner GCP uses east-positive longitude and planetocentric latitude")
        if not -90 <= region.lat[0] <= region.lat[1] <= 90:
            raise ValueError("Diviner GCP needs ordered latitude bounds in [-90, 90]")
        lat, lon = _axes(region)
        selection = region
        if region.crosses_lon_boundary:
            alternate = region.to_lon_domain(
                "-180_180" if region.lon_domain == "0_360" else "0_360"
            )
            _, alternate_lon = _axes(alternate)
            if alternate_lon[-1] - alternate_lon[0] < lon[-1] - lon[0]:
                selection = alternate
        bounds = floor(local_time_hours * 4) / 4
        files = tuple(_filename(int(band)) for band in np.unique(np.floor(lat / 10) * 10))
        archive = ArchiveFiles(self.body.store, "moon", "pds-diviner", _BASE_URL)
        return LoadPlan(
            dataset_id=f"moon.{_SCHEMA.name}",
            files=tuple(archive.planned(name) for name in files),
            download=self.body.download,
            parameters=dict(
                source=_SOURCE,
                region=region,
                lon_domain=selection.lon_domain,
                local_time_bounds_hours=(bounds, bounds + 0.25),
                remote_files=tuple(_BASE_URL + name for name in files),
            ),
        )

    def load(
        self,
        *,
        local_time_hours: float = 12,
        region: Region | None = None,
        store: Store | None = None,
        download: DownloadMode | None = None,
    ) -> RasterLayer:
        """Read the latitude bands intersecting a region, without averaging time bins."""
        plan = self.plan(local_time_hours=local_time_hours, region=region)
        selection = cast(Region, plan.parameters["region"]).to_lon_domain(
            plan.parameters["lon_domain"]
        )
        lat, lon = _axes(selection)
        lower, upper = plan.parameters["local_time_bounds_hours"]
        archive = ArchiveFiles(store or self.body.store, "moon", "pds-diviner", _BASE_URL)
        policy = self.body.download if download is None else resolve_download_mode(download)
        tables = []
        paths = []
        for url in plan.parameters["remote_files"]:
            path = archive.fetch(url.removeprefix(_BASE_URL), download=policy)
            if path is None:
                raise DatasetNotFoundError(f"Diviner GCP table is unavailable for {policy=}: {url}")
            paths.append(path)
            try:
                with pd.read_csv(
                    path, usecols=list(_COLUMNS), skipinitialspace=True, chunksize=100_000
                ) as chunks:
                    for chunk in chunks:
                        if selection.lon_domain == "0_360":
                            chunk["clon"] %= 360
                        rows = (
                            chunk["ltim"].ge(lower)
                            & chunk["ltim"].lt(upper)
                            & chunk["clat"].isin(lat)
                            & chunk["clon"].isin(lon)
                        )
                        tables.append(chunk.loc[rows, ["clat", "clon", "tbol"]])
            except ValueError as exc:
                raise DecodeError(f"Invalid Diviner GCP table: {path}") from exc
        points = pd.concat(tables, ignore_index=True)
        if len(points) != lat.size * lon.size or points.duplicated(["clat", "clon"]).any():
            raise DecodeError("Diviner GCP tables do not contain every selected grid cell once")
        raster_lon = np.arange(lon[0], lon[-1] + 0.5, 0.5)
        grid = points.pivot(index="clat", columns="clon", values="tbol").reindex(
            index=lat, columns=raster_lon
        )
        return RasterLayer(
            grid.replace([-9998, -9999], np.nan).to_numpy(),
            lat=lat,
            lon=raster_lon,
            product=_SCHEMA.name,
            variable=_SCHEMA.name,
            units=_SCHEMA.units,
            source=_SOURCE,
            lon_domain=selection.lon_domain,
            path=paths[0] if len(paths) == 1 else None,
            metadata={
                **plan.to_metadata()["parameters"],
                "local_time_hours": (lower + upper) / 2,
                "source_files": tuple(
                    path.relative_to(archive.store.raw_path().parent).as_posix() for path in paths
                ),
            },
        )


def _axes(region: Region) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    lat = np.arange(-89.75, 90, 0.5, dtype=np.float64)
    lon_start = 0.25 if region.lon_domain == "0_360" else -179.75
    lon = np.arange(720, dtype=np.float64) * 0.5 + lon_start
    lat = lat[(lat >= region.lat[0]) & (lat <= region.lat[1])]
    lon = lon[[region.contains_lon(float(value)) for value in lon]]
    if not lat.size or not lon.size:
        raise ValueError("Region does not include a Diviner GCP grid-cell centre")
    return lat, lon


def _filename(lower_latitude: int) -> str:
    upper_latitude = lower_latitude + 10
    hemisphere = "s" if lower_latitude < 0 else "n"
    return (
        f"global_cumul_avg_cyl_{abs(lower_latitude):02d}{hemisphere}"
        f"{abs(upper_latitude):02d}{hemisphere}_002.tab"
    )
