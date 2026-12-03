"""Read labelled PDS4 tables and retain their field metadata and source files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from xml.etree import ElementTree

import numpy as np
import pandas as pd

from sopran.core.archive import ArchiveFiles
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import DatasetNotFoundError, DecodeError

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange


def _label(path: Path) -> tuple[ElementTree.Element, tuple[str, ...]]:
    try:
        root = ElementTree.parse(path).getroot()
    except ElementTree.ParseError as exc:
        raise DecodeError(f"Invalid PDS4 XML label: {path}") from exc
    names = tuple(
        dict.fromkeys(node.text or "" for node in root.findall(".//{*}File/{*}file_name"))
    )
    for name in names:
        if (
            not name
            or PurePosixPath(name).name != name
            or name in {".", ".."}
            or any(c in name for c in "\\:")
        ):
            raise DecodeError(f"Invalid PDS4 companion file name in {path}: {name!r}")
    return root, names


def read_pds4_table(
    path: Path | str, *, table: str | int = 0, utc: str | None = None, time: TimeRange | None = None
) -> xr.Dataset:
    """Read a labelled table, cropping UTC rows or checking product-level UTC coverage."""

    import xarray as xr

    try:
        from pds4_tools import read
        from pds4_tools.reader.data_types import data_type_convert_dates
    except ImportError as exc:
        raise RuntimeError('Install "sopran[pds]" to read PDS4 tables') from exc

    label = Path(path)
    root, names = _label(label)
    start_utc = root.findtext(".//{*}start_date_time")
    stop_utc = root.findtext(".//{*}stop_date_time")
    if time is not None and utc is None:
        if start_utc is None or stop_utc is None:
            raise DecodeError(f"PDS4 product has no UTC coverage: {label}")
        coverage_start, coverage_stop = pd.to_datetime(
            [start_utc, stop_utc], format="ISO8601", errors="coerce", utc=True
        )
        if pd.isna(coverage_start) or pd.isna(coverage_stop):
            raise DecodeError(f"PDS4 product has no UTC coverage: {label}")
        if coverage_start >= time.stop or coverage_stop < time.start:
            raise DatasetNotFoundError(
                f"PDS4 product does not overlap the requested UTC interval: {label}"
            )
    try:
        structures = read(str(label), lazy_load=True, quiet=True)
        structure = (
            structures[table]
            if isinstance(table, str)
            else [s for s in structures if s.is_table()][table]
        )
        if not structure.is_table():
            raise ValueError(f"{table!r} is not a PDS4 table")
        fields = structure.as_masked().fields
    except (IndexError, KeyError, TypeError, ValueError, OSError) as exc:
        raise DecodeError(f"Could not read PDS4 table {table!r} from {label}") from exc

    variables: dict[str, xr.DataArray] = {}
    for field in fields:
        meta = field.meta_data
        name = str(meta["name"])
        if name in variables:
            name = str(meta.full_name())
        attrs = {key: meta[key] for key in ("description", "data_type") if key in meta}
        if "unit" in meta:
            attrs["units"] = meta["unit"]
        dims = ("record", *(f"{name}_axis_{i}" for i in range(1, field.ndim)))
        variables[name] = xr.DataArray(field, dims=dims, attrs=attrs)
    result = xr.Dataset(
        variables,
        attrs={
            "product_id": root.findtext(".//{*}logical_identifier"),
            "version": root.findtext(".//{*}Identification_Area/{*}version_id"),
            "start_utc": start_utc,
            "stop_utc": stop_utc,
            "source_files": (str(label), *(str(label.with_name(name)) for name in names)),
        },
    )
    if utc is not None:
        time_field = structure.field(utc)
        times = np.asarray(data_type_convert_dates(time_field), dtype="datetime64[ns]")
        if np.isnat(times).any():
            raise DecodeError(f"Invalid UTC records in {utc!r}: {label}")
        result = result.assign_coords(time=("record", times, {"time_scale": "UTC"})).swap_dims(
            {"record": "time"}
        )
        if time is not None:
            start = np.datetime64(time.start.replace(tzinfo=None), "ns")
            stop = np.datetime64(time.stop.replace(tzinfo=None), "ns")
            result = result.isel(time=np.flatnonzero((times >= start) & (times < stop)))
    return result


@dataclass(frozen=True)
class Pds4Files:
    """Locate a PDS4 label and its detached data in the Store."""

    files: ArchiveFiles
    directory: str
    download: DownloadMode

    def plan(self, product: str) -> str:
        self.files.path(self.directory + product)
        return self.files.base_url + self.directory + product

    def fetch(self, product: str, *, download: DownloadMode | None = None) -> Path:
        policy = self.download if download is None else resolve_download_mode(download)
        relative = PurePosixPath(self.directory + product)
        path = self.files.fetch(relative.as_posix(), download=policy)
        if path is None:
            raise DatasetNotFoundError(self.plan(product))
        _, names = _label(path)
        for name in names:
            companion = relative.with_name(name).as_posix()
            if self.files.fetch(companion, download=policy) is None:
                raise DatasetNotFoundError(self.files.base_url + companion)
        return path


@dataclass(frozen=True)
class Pds4TableSource(Pds4Files):
    """Read a product selected by its label path below a known provider directory."""

    utc: str | None = None
    default_time: TimeRange | None = None

    def load(
        self,
        product: str,
        *,
        download: DownloadMode | None = None,
        table: str | int = 0,
        time: TimeRange | None = None,
    ) -> xr.Dataset:
        """Fetch the XML and companion data files into the Store and read a table."""

        return self.read_product(self.fetch(product, download=download), table=table, time=time)

    def read_product(
        self, path: Path | str, *, table: str | int = 0, time: TimeRange | None = None
    ) -> xr.Dataset:
        """Read a locally available label and its neighbouring files."""

        return read_pds4_table(path, table=table, utc=self.utc, time=time or self.default_time)


def read_pds4_array(path: Path | str, name: str) -> xr.DataArray:
    """Read a named array with the axes described by its PDS4 label."""

    import xarray as xr

    try:
        from pds4_tools import read
    except ImportError as exc:
        raise RuntimeError('Install "sopran[pds]" to read PDS4 arrays') from exc

    label = Path(path)
    root, files = _label(label)
    try:
        array = read(str(label), lazy_load=True, quiet=True)[name]
        if not array.is_array():
            raise ValueError(f"{name!r} is not a PDS4 array")
        axes = array.meta_data["Axis_Array"]
        axes = (
            [axes]
            if isinstance(axes, dict)
            else sorted(axes, key=lambda axis: axis["sequence_number"])
        )
        values = array.as_masked().data
    except (IndexError, KeyError, TypeError, ValueError, OSError) as exc:
        raise DecodeError(f"Could not read PDS4 array {name!r} from {label}") from exc
    return xr.DataArray(
        values,
        name=name,
        dims=tuple(axis["axis_name"] for axis in axes),
        attrs={
            "description": array.meta_data.get("description", ""),
            "product_id": root.findtext(".//{*}logical_identifier"),
            "source_files": (str(label), *(str(label.with_name(file)) for file in files)),
        },
    )
