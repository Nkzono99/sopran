from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from sopran.core.plan import LoadPlan


@dataclass(frozen=True)
class SurfaceSource:
    """A distributed Moon surface file and where it lives in the Store.

    The file is stored at ``raw/moon/<provider>/<provider_path>``. ``provider_path``
    is the file's path in the distributor's archive (taken from the download URL
    path, or from the distributor's folder or record when the URL carries none).
    ``url`` is the direct download URL; sources without one need manual acquisition.
    ``frame`` is the body-fixed frame of the product's longitude and latitude and
    ``frame_basis`` cites where that comes from.
    """

    source_id: str
    product: str
    provider: str
    provider_path: str
    description: str
    base_url: str = ""
    url: str | None = None
    landing_page: str | None = None
    original_url: str | None = None
    size: str | None = None
    version: str | None = None
    scale: float | None = None
    offset: float | None = None
    manual_note: str | None = None
    sha256: str | None = None
    license_note: str | None = None
    frame: str = "MOON_ME"
    frame_basis: str | None = None

    @property
    def filename(self) -> str:
        return PurePosixPath(self.provider_path).name

    @property
    def manual(self) -> bool:
        """True when SOPRAN cannot download the file and it must be placed by hand."""

        return self.url is None

    @property
    def raw_path(self) -> str:
        """Store-root-relative location of the file."""

        return f"raw/moon/{self.provider}/{self.provider_path}"

    def to_metadata(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "product": self.product,
            "provider": self.provider,
            "provider_path": self.provider_path,
            "filename": self.filename,
            "description": self.description,
            "url": self.url,
            "landing_page": self.landing_page,
            "original_url": self.original_url,
            "size": self.size,
            "version": self.version,
            "scale": self.scale,
            "offset": self.offset,
            "manual_note": self.manual_note,
            "sha256": self.sha256,
            "license_note": self.license_note,
            "frame": self.frame,
            "frame_basis": self.frame_basis,
        }


def metadata_value(value: Any) -> Any:
    """JSON-ready description of a plan parameter.

    Plans inside parameters (``dem=moon.dem.plan(...)``) are reduced to their
    dataset id and parameters, so that the description does not depend on which
    files happen to be in the Store; rasters are described by their spec.
    """

    if isinstance(value, LoadPlan):
        return {"dataset_id": value.dataset_id, "parameters": plan_parameters(value)}
    if hasattr(value, "to_metadata"):
        return value.to_metadata()
    spec = getattr(value, "spec", None)
    spec_metadata = getattr(spec, "to_metadata", None)
    if callable(spec_metadata):
        return spec_metadata()
    if isinstance(value, Mapping):
        return {str(key): metadata_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [metadata_value(item) for item in value]
    return value


def plan_parameters(plan: LoadPlan) -> dict[str, Any]:
    """JSON-ready parameters of ``plan``, as recorded in the metadata of its product."""

    return {str(key): metadata_value(item) for key, item in plan.parameters.items()}


def format_list(values: Iterable[object]) -> str:
    items = tuple(str(value) for value in values)
    return ", ".join(items) if items else "none"
