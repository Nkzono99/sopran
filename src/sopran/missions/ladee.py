"""Selected calibrated LADEE LDEX, NMS and UVS archive products."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.pds4 import Pds4TableSource, read_pds4_table
from sopran.core.sources import register_source
from sopran.core.store import Store

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.core.view import View

_BASE = "https://pdsatmospheres.nmsu.edu/PDS/data/PDS4/LADEE/"


class LadeeUvs:
    def __init__(self, files: ArchiveFiles, policy: DownloadMode, time: TimeRange | None) -> None:
        self.spectra = Pds4TableSource(
            files, "uvs_bundle/data_calibrated/", policy, default_time=time
        )
        self.calibration = Pds4TableSource(files, "uvs_bundle/calibration/", policy)

    def load(
        self, product: str, *, download: DownloadMode | None = None, time: TimeRange | None = None
    ) -> xr.Dataset:
        """Read a calibrated UVS spectrum on its PDS wavelength grid in nm."""

        spectrum = self.spectra.load(product, download=download, time=time)
        wavelengths = self.calibration.load("wavelength.xml", download=download)
        return self._with_wavelength(spectrum, wavelengths)

    def read_product(self, label: Path | str, *, wavelength_label: Path | str) -> xr.Dataset:
        return self._with_wavelength(
            self.spectra.read_product(label), read_pds4_table(wavelength_label)
        )

    def _with_wavelength(self, spectrum: xr.Dataset, wavelengths: xr.Dataset) -> xr.Dataset:
        spectrum = spectrum.assign_coords(
            pixel=("record", wavelengths.Bin.values),
            wavelength=("record", wavelengths.Wavelength.values, {"units": "nm"}),
        ).swap_dims({"record": "wavelength"})
        spectrum.attrs["source_files"] += wavelengths.attrs["source_files"]
        return spectrum


class Ladee:
    """Read individual labelled dust impacts, mass scans and UVS spectra."""

    def __init__(
        self,
        *,
        store: Store | None = None,
        download: DownloadMode | None = None,
        time: TimeRange | None = None,
    ) -> None:
        files = ArchiveFiles(store or Store(), "ladee", "pds-atmospheres", _BASE)
        policy = resolve_download_mode(download)
        self.ldex = Pds4TableSource(
            files, "ldex_bundle/data_calibrated/mass/", policy, "TIME", time
        )
        self.nms = Pds4TableSource(files, "nms_bundle/data_calibrated/", policy, default_time=time)
        self.uvs = LadeeUvs(files, policy, time)

    @classmethod
    def from_view(cls, view: View) -> Ladee:
        return cls(
            store=view.project.store,
            download=cast("DownloadMode | None", view.context.download),
            time=view.time,
        )


register_source("ladee", "sopran.missions.ladee:Ladee.from_view")
