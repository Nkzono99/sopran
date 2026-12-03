"""GRAIL GL0420A lunar gravity field at points on a reference sphere."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import BackendError, DatasetNotFoundError, DecodeError
from sopran.core.pages import ProductDocumentation
from sopran.core.plan import LoadPlan
from sopran.core.schema import VariableSchema

if TYPE_CHECKING:
    import xarray as xr
    from numpy.typing import ArrayLike, NDArray

    from .api import Moon

_BASE = "https://pds-geosciences.wustl.edu/grail/grail-l-lgrs-5-rdr-v1/grail_1001/"
_PRODUCT = "shadr/jggrx_0420a_sha.tab"


@dataclass(frozen=True)
class GrailGravityModel:
    """Fully normalized GL0420A coefficients in the DE421 lunar PA frame."""

    coefficients: NDArray[np.float64]
    reference_radius_km: float
    gm_km3_s2: float
    files: tuple[Path, ...]

    def radial_gravity(
        self, *, lat: ArrayLike, lon: ArrayLike, altitude_km: float = 0, degree: int | None = None
    ) -> xr.DataArray:
        """Evaluate inward radial gravitational acceleration in m/s², above the reference radius."""

        import xarray as xr

        try:
            from pyshtools.expand import MakeGridPoint
        except ImportError as exc:
            raise BackendError('Install "sopran[grail]" for gravity evaluation') from exc

        radius = self.reference_radius_km + altitude_km
        if not np.isfinite(altitude_km) or altitude_km < 0:
            raise ValueError("altitude_km must be finite and non-negative")
        lmax = self.coefficients.shape[1] - 1
        used = lmax if degree is None else degree
        if not 0 <= used <= lmax:
            raise ValueError(f"degree must be between 0 and {lmax}")
        latitude, longitude = np.broadcast_arrays(
            np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
        )
        if (
            not np.isfinite(latitude).all()
            or not np.isfinite(longitude).all()
            or (np.abs(latitude) > 90).any()
        ):
            raise ValueError("GRAIL requires finite longitudes and latitudes in [-90, 90]")
        ell = np.arange(used + 1)
        weights = (ell + 1) * (self.reference_radius_km / radius) ** ell
        weighted = self.coefficients[:, : used + 1, : used + 1] * weights[None, :, None]
        values = (
            self.gm_km3_s2
            * 1000
            / radius**2
            * np.asarray(MakeGridPoint(weighted, latitude, longitude, norm=1, csphase=1))
        )
        dims = tuple(f"point_{i}" for i in range(latitude.ndim))
        return xr.DataArray(
            values,
            dims=dims,
            name="radial_gravity",
            coords={
                "lat": (dims, latitude, {"units": "deg"}),
                "lon": (dims, longitude, {"units": "deg"}),
            },
            attrs={
                "units": "m/s^2",
                "positive": "inward",
                "frame": "MOON_PA_DE421",
                "model": "GL0420A",
                "normalization": "4pi",
                "reference_radius_km": self.reference_radius_km,
                "altitude_km": altitude_km,
                "degree": used,
                "source_files": tuple(map(str, self.files)),
            },
        )


class GrailGravity(ProductDocumentation):
    title = "GRAIL GL0420A"
    docs_path = "data/moon/"
    description = "Normalized lunar gravity coefficients through degree and order 420."
    example_code = "model = spn.moon.gravity.load()"

    def schema(self) -> VariableSchema:
        return VariableSchema("gravity_coefficients", ("degree", "order"), "1")

    def __init__(self, body: Moon) -> None:
        self.body = body

    def plan(self) -> LoadPlan:
        files = ArchiveFiles(self.body.store, "moon", "pds-grail", _BASE)
        return LoadPlan("moon.gravity", files=(files.planned(_PRODUCT),
                        files.planned(_PRODUCT.removesuffix(".tab") + ".lbl", role="label")),
                        download=self.body.download)

    def load(self, *, download: DownloadMode | None = None) -> GrailGravityModel:
        files = ArchiveFiles(self.body.store, "moon", "pds-grail", _BASE)
        policy = self.body.download if download is None else resolve_download_mode(download)
        path = files.fetch(_PRODUCT, download=policy)
        if path is None:
            raise DatasetNotFoundError(_BASE + _PRODUCT)
        label = files.fetch(_PRODUCT.removesuffix(".tab") + ".lbl", download=policy)
        return self.read_product(path, label=label)

    def read_product(self, path: Path | str, *, label: Path | None = None) -> GrailGravityModel:
        """Read the GL0420A ASCII spherical harmonic coefficient table."""

        source = Path(path)
        try:
            with source.open(encoding="ascii") as stream:
                header = stream.readline().split(",")
                radius, gm = float(header[0]), float(header[1])
                degree, order, norm = (int(header[i]) for i in (3, 4, 5))
                if norm != 1 or degree != order or degree != 420 or radius <= 0 or gm <= 0:
                    raise ValueError("Unexpected GL0420A header")
                rows = np.loadtxt(stream, delimiter=",", usecols=(0, 1, 2, 3))
            n, m = rows[:, :2].astype(int).T
            expected = (degree + 1) * (degree + 2) // 2 - 1
            if (
                len(n) != expected
                or (n < 1).any()
                or (n > degree).any()
                or (m < 0).any()
                or (m > n).any()
            ):
                raise ValueError("Invalid GL0420A coefficient indices")
            if np.unique(n * (degree + 1) + m).size != expected or not np.isfinite(rows).all():
                raise ValueError("Invalid GL0420A coefficients")
        except (IndexError, ValueError) as exc:
            raise DecodeError(f"Invalid GL0420A coefficient table: {path}") from exc
        coefficients = np.zeros((2, degree + 1, order + 1))
        coefficients[0, 0, 0] = 1.0
        coefficients[:, n, m] = rows[:, 2:4].T
        coefficients.flags.writeable = False
        return GrailGravityModel(
            coefficients, radius, gm, (source,) if label is None else (label, source)
        )
