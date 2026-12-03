"""Chandrayaan-1 SWIM and CENA product discovery through ESA PSA EPN-TAP."""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlencode

import pandas as pd

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.contract import DataEndpoint
from sopran.core.errors import DatasetNotFoundError, DecodeError
from sopran.core.pages import GuidePage, InfoPage, public_doc_urls
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema
from sopran.core.store import Store
from sopran.core.time import TimeRange

from .m3 import MoonMineralogyMapper
from .sara import CENA_SCHEMA, SWIM_SCHEMA, SaraObservation, Sensor, read_product

if TYPE_CHECKING:
    from sopran.core.view import View

_PSA = "https://psa.esa.int/psa-tap/"
_DOCS = public_doc_urls("data/chandrayaan1/")
_PRODUCT = re.compile(r"SARA_(?:SWIM|CENA)_[A-Z0-9_]+")
_MISSING = Literal["empty", "warn", "error"]
_MAX_RECORDS = 10000


class Chandrayaan1:
    """Chandrayaan-1 mission with the SARA SWIM and CENA instruments."""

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
        self.sara = Sara(self)
        self.m3 = MoonMineralogyMapper(self)

    @classmethod
    def from_view(cls, view: View) -> Chandrayaan1:
        return cls(
            store=view.project.store,
            download=resolve_download_mode(view.context.download),
            view=view,
        )

    def endpoints(self) -> dict[str, DataEndpoint]:
        return {"sara.swim": self.sara.swim, "sara.cena": self.sara.cena, "m3": self.m3}

    def example(self) -> GuidePage:
        return self.sara.swim.example()

    def info(self) -> InfoPage:
        return InfoPage(
            "Chandrayaan-1", ("sara: SWIM and CENA EDR data", "m3: Level 2 reflectance strips")
        )

    def guide(self, *, language: str = "ja") -> GuidePage:
        url = _DOCS[language]
        return GuidePage(
            "Chandrayaan-1 SARA",
            f"[Chandrayaan-1 SARA]({url})",
            "ESA PSA",
            url=url,
            language=language,
            available_languages=("ja", "en"),
            urls=_DOCS,
            translations={lang: f"[Chandrayaan-1 SARA]({page})" for lang, page in _DOCS.items()},
        )


class Sara:
    def __init__(self, mission: Chandrayaan1) -> None:
        self.swim = SaraSensor(mission, "swim")
        self.cena = SaraSensor(mission, "cena")

    def schema(self) -> InstrumentSchema:
        return InstrumentSchema(
            "chandrayaan1", "sara", (*SWIM_SCHEMA.variables, *CENA_SCHEMA.variables)
        )

    def info(self) -> InfoPage:
        return InfoPage("SARA", ("SWIM ion and CENA energetic neutral atom products",))

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.swim.guide(language=language)

    def example(self) -> GuidePage:
        return self.swim.example()


@dataclass(frozen=True)
class SaraSensor:
    mission: Chandrayaan1
    sensor: Sensor

    def schema(self) -> InstrumentSchema:
        return SWIM_SCHEMA if self.sensor == "swim" else CENA_SCHEMA

    def info(self) -> InfoPage:
        return InfoPage(self.sensor.upper(), ("PDS3 EDR matrices separated by source product",))

    def guide(self, *, language: str = "ja") -> GuidePage:
        return self.mission.guide(language=language)

    def example(self) -> GuidePage:
        times = (
            ("2009-03-09T04:34:48", "2009-03-09T04:34:50")
            if self.sensor == "swim"
            else ("2008-12-08T11:54:53", "2008-12-08T11:54:54")
        )
        return GuidePage(
            "Chandrayaan-1 SARA example",
            "```python\n"
            f"sensor = spn.chandrayaan1.sara.{self.sensor}\n"
            f"products = sensor.load(spn.period({times[0]!r}, {times[1]!r}))\n"
            "```",
            "ESA PSA",
        )

    def plan(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        include_questionable: bool = False,
    ) -> LoadPlan:
        view = self.mission.view
        time = time or (view.time if view else None)
        if time is None:
            raise ValueError("Pass a TimeRange or use a View with time")
        dataset = f"CH1ORB-L-SARA-2-NPO-EDR-{self.sensor.upper()}-V1.0"
        query = (
            "SELECT obs_id, granule_uid, time_min, time_max, label_url FROM psa.epn_core "
            f"WHERE obs_id LIKE '{dataset}:DATA:%' ORDER BY time_min, obs_id"
        )
        params = urlencode(
            {
                "REQUEST": "doQuery",
                "LANG": "ADQL",
                "FORMAT": "csv",
                "MAXREC": _MAX_RECORDS,
                "QUERY": query,
            }
        )
        archive = ArchiveFiles(self.mission.store, "chandrayaan1", "esa-psa", _PSA)
        catalog = archive.planned(
            f"{dataset}/catalog.csv", url=_PSA + "tap/sync?" + params, role="catalog"
        )
        files = [catalog]
        local = next((p for p in archive.locations(catalog.provider_path) if p.is_file()), None)
        if local is not None:
            for obs_id, uid in _products(local, time, include_questionable):
                _, path, url = _product_location(dataset, obs_id, uid)
                files.append(archive.planned(path, time=time, url=url))
        return LoadPlan(
            f"chandrayaan1.sara.{self.sensor}",
            time,
            tuple(files),
            {"archive_dataset": dataset, "include_questionable": include_questionable},
            download or self.mission.download,
            notes=("Overlapping observation ZIPs are selected from the ESA catalog.",),
        )

    def read_product(self, path: Path | str, *, time: TimeRange | None = None) -> SaraObservation:
        """Read a locally available ESA ZIP without querying the archive."""
        return read_product(Path(path), self.sensor, time)

    def load(
        self,
        time: TimeRange | None = None,
        *,
        download: DownloadMode | None = None,
        missing: _MISSING = "empty",
        include_questionable: bool = False,
    ) -> tuple[SaraObservation, ...]:
        """Return one observation object per overlapping archive product."""
        if missing not in ("empty", "warn", "error"):
            raise ValueError("missing must be 'empty', 'warn', or 'error'")
        plan = self.plan(time, download=download, include_questionable=include_questionable)
        assert plan.time is not None
        dataset = plan.parameters["archive_dataset"]
        entry = plan.files[0]
        policy = self.mission.download if download is None else resolve_download_mode(download)
        archive = ArchiveFiles(self.mission.store, "chandrayaan1", "esa-psa", _PSA)
        catalog = archive.fetch(entry.provider_path, download=policy, url=entry.url)
        if catalog is None:
            _report_missing(f"Missing SARA product catalog: {entry.url}", missing)
            return ()

        products = _products(catalog, plan.time, include_questionable)
        observations = []
        unavailable = []
        for obs_id, granule_uid in products:
            product, relative, url = _product_location(dataset, obs_id, granule_uid)
            path = archive.fetch(relative, download=policy, url=url)
            if path is None:
                unavailable.append(product)
                continue
            observation = self.read_product(path, time=plan.time)
            if observation.product_id != product:
                raise DecodeError(f"SARA product ID differs from the catalog: {path}")
            if observation.accumulation_counts.to_xarray().sizes["time"]:
                observations.append(observation)
        if unavailable or not observations:
            detail = f"missing {', '.join(unavailable)}" if unavailable else "no matching samples"
            _report_missing(f"{self.sensor.upper()} unavailable for {plan.time}: {detail}", missing)
        return tuple(observations)


def _report_missing(message: str, missing: _MISSING) -> None:
    if missing == "error":
        raise DatasetNotFoundError(message)
    if missing == "warn":
        warnings.warn(message, UserWarning, stacklevel=3)


def _product_location(dataset: str, obs_id: str, granule_uid: str) -> tuple[str, str, str]:
    product = obs_id.rsplit(":", 1)[-1]
    identifier, _, version = granule_uid.rpartition("::")
    if (
        not _PRODUCT.fullmatch(product)
        or obs_id != f"{dataset}:DATA:{product}"
        or identifier != obs_id
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version)
    ):
        raise DecodeError(f"Unexpected SARA archive product identifier: {obs_id}")
    query = urlencode(
        {
            "retrieval_access": "DIRECT",
            "retrieval_type": "PRODUCT",
            "tapclient": "EPN-TAP",
            "id": granule_uid,
        }
    )
    return product, f"{dataset}/{product}_{version}.zip", _PSA + "data?" + query


def _products(catalog: Path, time: TimeRange, include_questionable: bool) -> list[tuple[str, str]]:
    try:
        frame = pd.read_csv(
            catalog, usecols=["obs_id", "granule_uid", "time_min", "time_max", "label_url"]
        )
        if len(frame) >= _MAX_RECORDS or frame["label_url"].isna().any():
            raise ValueError("Incomplete PSA catalog")
        # TAP publishes Julian days at double precision. Pad the catalog filter
        # by 1 ms, then apply the exact half-open cutoff to record UTC times.
        start = 2440587.5 + (time.start.timestamp() - 0.001) / 86400
        stop = 2440587.5 + (time.stop.timestamp() + 0.001) / 86400
        frame = frame[(frame.time_min < stop) & (frame.time_max >= start)]
        if not include_questionable:
            frame = frame[~frame.label_url.str.contains("/QUESTIONABLE/", case=False, regex=False)]
        frame = frame.drop_duplicates(subset="obs_id", keep="last")
        return list(zip(frame.obs_id.astype(str), frame.granule_uid.astype(str), strict=True))
    except (TypeError, ValueError) as exc:
        raise DecodeError(f"Invalid SARA product catalog: {catalog}") from exc
