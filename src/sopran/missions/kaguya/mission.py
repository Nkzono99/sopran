"""``spn.Kaguya``: the KAGUYA/SELENE data source and its instruments.

The instruments live in their own modules: PACE (:mod:`.pace_endpoints`), LMAG
(:mod:`.lmag_endpoints`), LRS (:mod:`.lrs_endpoints`) and orbit geometry
(:mod:`.orbit`); file retrieval and the Store layout are in :mod:`.archive`.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.contract import DataEndpoint
from sopran.core.pages import GuidePage, InfoPage
from sopran.core.store import Store
from sopran.missions.kaguya.archive import KaguyaArchive
from sopran.missions.kaguya.guides import example_page, read_guide
from sopran.missions.kaguya.lmag_endpoints import LmagInstrument
from sopran.missions.kaguya.lrs_endpoints import LrsInstrument
from sopran.missions.kaguya.orbit import GeometryArrayEndpoint, OrbitInstrument
from sopran.missions.kaguya.pace_endpoints import PaceInstrument

if TYPE_CHECKING:
    from sopran.core.view import View

_PACE_SENSORS = ("esa1", "esa2", "ima", "iea")


class Kaguya:
    """Object-oriented entry point for KAGUYA/SELENE public data.

    Files are read from the Store (``raw/kaguya/darts-pds3/...``), then from the
    read-only PDS mirrors ``data_root`` and ``fallback_roots`` (provider layout),
    then from the shared raw directory, and are retrieved into the Store per
    ``download``.
    """

    def __init__(
        self,
        *,
        store: Store | None = None,
        data_root: Path | str | None = None,
        fallback_roots: Iterable[Path | str] = (),
        download: DownloadMode | None = None,
        view: View | None = None,
    ) -> None:
        self.download = resolve_download_mode(download)
        self.store = store or Store()
        self.view = view
        self.archive = KaguyaArchive.create(
            self.store, data_root=data_root, fallback_roots=fallback_roots
        )
        self.esa1: PaceInstrument = PaceInstrument(self, "ESA1")
        self.esa2: PaceInstrument = PaceInstrument(self, "ESA2")
        self.ima: PaceInstrument = PaceInstrument(self, "IMA")
        self.iea: PaceInstrument = PaceInstrument(self, "IEA")
        self.lmag: LmagInstrument = LmagInstrument(self)
        self.lrs: LrsInstrument = LrsInstrument(self)
        self.orbit: OrbitInstrument = OrbitInstrument(self)
        self.sza: GeometryArrayEndpoint = self.orbit.sza

    @classmethod
    def from_view(cls, view: View) -> Kaguya:
        """Build a mission whose endpoints default to the view's time and context."""

        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            view=view,
        )

    def download_mode(self, download: object | None = None) -> DownloadMode:
        """``download`` validated, else the mission's default policy."""

        if download is None:
            return self.download
        return resolve_download_mode(str(download))

    def endpoints(self) -> dict[str, DataEndpoint]:
        """Every loadable product, keyed by its attribute path (``"esa1.counts"``).

        Aliases (``esa1.eflux``, ``lmag.b``, ``lrs.npw.rx1``, ``sza``) are left out.
        """

        found: dict[str, DataEndpoint] = {}
        instruments: dict[str, PaceInstrument | LmagInstrument | LrsInstrument | OrbitInstrument]
        instruments = {name: getattr(self, name) for name in _PACE_SENSORS}
        instruments.update(lmag=self.lmag, lrs=self.lrs, orbit=self.orbit)
        for prefix, instrument in instruments.items():
            for name, endpoint in instrument.endpoints().items():
                found[f"{prefix}.{name}"] = cast(DataEndpoint, endpoint)
        return found

    def info(self) -> InfoPage:
        return InfoPage(
            title="KAGUYA",
            lines=(
                "esa1: PACE Electron Spectrum Analyzer 1",
                "esa2: PACE Electron Spectrum Analyzer 2",
                "ima: PACE Ion Mass Analyzer",
                "iea: PACE Ion Energy Analyzer",
                "lmag: Lunar MAGnetometer",
                "lrs: Lunar Radar Sounder plasma wave spectra",
                "orbit: spacecraft geometry from the LMAG files",
                "sza: shortcut for orbit.sza",
                "endpoints(): every loadable product",
            ),
        )

    def guide(self, topic: str | None = None, *, language: str = "ja") -> GuidePage:
        if topic is None:
            return read_guide("README.md", title="KAGUYA/SELENE", language=language)
        normalized = topic.lower().replace("-", "").replace("_", "")
        pace_topics = {
            "esa1": self.esa1,
            "esas1": self.esa1,
            "paceesa1": self.esa1,
            "esa2": self.esa2,
            "esas2": self.esa2,
            "paceesa2": self.esa2,
            "ima": self.ima,
            "paceima": self.ima,
            "iea": self.iea,
            "paceiea": self.iea,
        }
        if normalized in pace_topics:
            return pace_topics[normalized].guide(language=language)
        if normalized in {"lmag", "mag"}:
            return self.lmag.guide(language=language)
        if normalized in {"lrs", "npw", "wfc"}:
            return self.lrs.guide(language=language)
        if normalized in {"orbit", "sza"}:
            return self.orbit.guide(language=language)
        raise KeyError(f"Unknown KAGUYA guide topic: {topic}")

    def help(self, topic: str | None = None, *, language: str = "ja") -> GuidePage:
        return self.guide(topic, language=language)

    def example(self) -> GuidePage:
        return example_page(
            "KAGUYA Example",
            """
import sopran as spn

store = spn.Store("/path/to/sopran_data")
kg = spn.Kaguya(store=store)
time = spn.day("2008-01-01")

print(kg.esa1.counts.plan(time))
counts = kg.esa1.counts.load(time)
fig = counts.plot()
""",
        )


__all__ = ["Kaguya"]
