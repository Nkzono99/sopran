"""Archive layout, guide pages and time selection shared by the OMNI products."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from sopran.core.archive import ArchiveFiles
from sopran.core.pages import GuidePage, public_doc_urls
from sopran.core.raw_layout import RawLocation, register_raw_layout_rule
from sopran.core.store import Store
from sopran.core.time import TimeRange, day, period

#: Every OMNI file is stored at ``raw/omni/nasa-spdf/<path below this URL>``.
SPDF_OMNI_URL = "https://spdf.gsfc.nasa.gov/pub/data/omni/"
HRO_DIRECTORIES = ("hro_1min", "hro_5min", "hro2_1min", "hro2_5min")
DOCS = public_doc_urls("data/omni/")
LANGUAGES = ("ja", "en")


def omni_files(store: Store, *, timeout_seconds: float) -> ArchiveFiles:
    """OMNI files of the SPDF archive, stored below ``raw/omni/nasa-spdf/``."""

    return ArchiveFiles(store, "omni", "nasa-spdf", SPDF_OMNI_URL, timeout_seconds)


def hourly_provider_path(year: int) -> str:
    return f"low_res_omni/omni2_{year:04d}.dat"


def hro_filename(directory: str, year: int, month: int) -> str:
    """Monthly CDAWeb file name for ``directory`` such as ``hro_1min`` or ``hro2_5min``."""

    return f"omni_{directory}_{year:04d}{month:02d}01_v01.cdf"


def hro_provider_path(directory: str, year: int, month: int) -> str:
    return f"omni_cdaweb/{directory}/{year:04d}/{hro_filename(directory, year, month)}"


_HOURLY_NAME = re.compile(r"omni2_\d{4}\.dat")
_YEAR = re.compile(r"\d{4}")


def legacy_omni_location(
    path: PurePosixPath, manifest: Mapping[str, Any] | None
) -> RawLocation | None:
    """Location of a file written by earlier versions directly below ``raw/omni/``.

    Hourly files were ``raw/omni/omni2_YYYY.dat`` and HRO files
    ``raw/omni/<hro directory>/YYYY/<file>``, with or without a manifest.
    """

    parts = path.parts
    if len(parts) == 2 and _HOURLY_NAME.fullmatch(parts[1]):
        provider_path = f"low_res_omni/{parts[1]}"
    elif len(parts) == 4 and parts[1] in HRO_DIRECTORIES and _YEAR.fullmatch(parts[2]):
        provider_path = f"omni_cdaweb/{parts[1]}/{parts[2]}/{parts[3]}"
    else:
        return None
    recorded = manifest or {}
    return RawLocation(
        "omni",
        "nasa-spdf",
        provider_path,
        download_url=recorded.get("download_url") or SPDF_OMNI_URL + provider_path,
        data_version=recorded.get("version"),
    )


register_raw_layout_rule("omni", legacy_omni_location)


def guide_page(title: str, language: str, pages: Mapping[str, str]) -> GuidePage:
    """Guide in ``language`` with the other language as translation and public doc links."""

    if language not in LANGUAGES:
        raise ValueError(f"OMNI guide language is not available: {language}")
    texts = {lang: pages[lang].format(url=DOCS[lang]) for lang in LANGUAGES}
    return GuidePage(
        title=title,
        markdown=texts[language],
        source="sopran.missions.omni",
        url=DOCS[language],
        urls=DOCS,
        language=language,
        available_languages=LANGUAGES,
        translations={lang: text for lang, text in texts.items() if lang != language},
    )


def example_page(title: str, code: str) -> GuidePage:
    return GuidePage(
        title=title,
        markdown=f"# {title}\n\n```python\n{code.strip()}\n```\n",
        source="sopran.missions.omni.examples",
    )


def time_range(time: object | None, stop: object | None, *, label: str) -> TimeRange:
    """``time`` as a TimeRange: a TimeRange, a day, or ``period(time, stop)``."""

    if time is None:
        raise ValueError(
            f"{label} needs a time range. Specify one, as in "
            'spn.omni.load(spn.day("2008-05-01")), or use spn.view(time=...).omni'
        )
    if isinstance(time, TimeRange):
        if stop is not None:
            raise ValueError("stop cannot be combined with a TimeRange")
        return time
    return day(time) if stop is None else period(time, stop)


def intersection(first: TimeRange, second: TimeRange) -> TimeRange | None:
    start = max(first.start, second.start)
    stop = min(first.stop, second.stop)
    return TimeRange(start, stop) if start < stop else None
