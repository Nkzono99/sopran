"""Read labelled PDS4 tables and retain their field metadata and source files.

The PDS archive missions (Apollo, LADEE, IM-1, Chandrayaan, Blue Ghost and Lunar
Prospector) also share the pieces here: a label with its companion data files
planned and retrieved through :class:`~sopran.core.archive.ArchiveFiles`, the UTC
coverage written in a label, local label catalogs, and guide pages that link the
public documentation.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from xml.etree import ElementTree

import numpy as np
import pandas as pd

from sopran.core.archive import ArchiveFiles
from sopran.core.availability import MissingReason, MissingUnit
from sopran.core.config import DownloadMode, resolve_download_mode
from sopran.core.errors import BackendError, DatasetNotFoundError, DecodeError
from sopran.core.pages import GuidePage, public_doc_urls
from sopran.core.plan import PlannedFile
from sopran.core.time import TimeRange, day

if TYPE_CHECKING:
    import xarray as xr

_GUIDE_LANGUAGES = ("ja", "en")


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


def label_coverage(path: Path | str) -> TimeRange | None:
    """UTC interval ``[start_date_time, stop_date_time]`` written in a PDS4 label.

    A label whose start equals its stop (a single spectrum) covers one microsecond.
    ``None`` when the label has no readable times.
    """

    root, _ = _label(Path(path))
    start, stop = root.findtext(".//{*}start_date_time"), root.findtext(".//{*}stop_date_time")
    if start is None or stop is None:
        return None
    first, last = pd.to_datetime(
        [start.strip(), stop.strip()], format="ISO8601", errors="coerce", utc=True
    )
    if pd.isna(first) or pd.isna(last):
        return None
    begin, end = first.to_pydatetime(), last.to_pydatetime()
    return TimeRange(begin, max(end, begin) + timedelta(microseconds=1))


def utc_field(path: Path | str, *, table: int = 0) -> str | None:
    """Name of the first date-time field of a labelled table, or ``None``.

    PDS4 date-time fields have a ``data_type`` beginning with ``ASCII_Date_Time``.
    Types ending in ``_UTC`` state UTC; for the others the field description says
    which time scale applies, so callers use this only for products documented in UTC.
    """

    root, _ = _label(Path(path))
    tables = [
        node
        for node in root.iter()
        if node.tag.rsplit("}", 1)[-1] in ("Table_Delimited", "Table_Character", "Table_Binary")
    ]
    if not 0 <= table < len(tables):
        return None
    for node in tables[table].iter():
        if node.tag.rsplit("}", 1)[-1] not in (
            "Field_Delimited",
            "Field_Character",
            "Field_Binary",
        ):
            continue
        data_type = (node.findtext("{*}data_type") or "").strip()
        if data_type.startswith("ASCII_Date_Time"):
            return (node.findtext("{*}name") or "").strip() or None
    return None


def read_pds4_table(
    path: Path | str, *, table: str | int = 0, utc: str | None = None, time: TimeRange | None = None
) -> xr.Dataset:
    """Read a labelled table, cropping UTC rows or checking product-level UTC coverage."""

    import xarray as xr

    try:
        from pds4_tools import read
        from pds4_tools.reader.data_types import data_type_convert_dates
    except ImportError as exc:
        raise BackendError('Install "sopran[pds]" to read PDS4 tables') from exc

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
class Pds4Product:
    """A label and its companion files in the Store, or why one of them is absent.

    ``provider_path`` is the archive path of the label; ``missing_path`` is the
    archive path of the first file that could not be found, with ``reason``.
    """

    product: str
    provider_path: str
    label: Path | None
    files: tuple[Path, ...] = ()
    reason: MissingReason | None = None
    missing_path: str | None = None

    @property
    def complete(self) -> bool:
        return self.reason is None and self.label is not None

    def missing_unit(self, time: TimeRange | None = None) -> MissingUnit | None:
        if self.reason is None:
            return None
        return MissingUnit(time, self.reason, self.missing_path or self.provider_path)


@dataclass(frozen=True)
class Pds4Files:
    """Locate a PDS4 label and its detached data in the Store."""

    files: ArchiveFiles
    directory: str
    download: DownloadMode

    def relative(self, product: str) -> str:
        """Archive path of a label given below :attr:`directory`."""

        return self.directory + product

    def planned(
        self, product: str, *, time: TimeRange | None = None, role: str = "data"
    ) -> tuple[PlannedFile, ...]:
        """Plan entries of a label and, when the label is local, its companion files."""

        relative = self.relative(product)
        label = self.files.planned(relative, time=time, role=role)
        entries = [label]
        local = self.local_label(product)
        if local is not None:
            try:
                _, names = _label(local)
            except DecodeError:
                names = ()
            entries.extend(
                self.files.planned(
                    PurePosixPath(relative).with_name(name).as_posix(), time=time, role=role
                )
                for name in names
            )
        return tuple(entries)

    def local_label(self, product: str) -> Path | None:
        """The label in the Store or the shared raw directory, without copying it."""

        return next(
            (path for path in self.files.locations(self.relative(product)) if path.is_file()),
            None,
        )

    def local_products(self, pattern: str = "*.xml") -> dict[str, Path]:
        """Labels below :attr:`directory` in the Store and the shared raw directory.

        Keys are label paths relative to :attr:`directory`; local copies win.
        """

        found: dict[str, Path] = {}
        root = self.directory.rstrip("/")
        for base in self.files.locations(root) if root else ():
            if not base.is_dir():
                continue
            for path in sorted(base.rglob(pattern)):
                if path.is_file() and ".sopran" not in path.name:
                    found.setdefault(path.relative_to(base).as_posix(), path)
        return dict(sorted(found.items()))

    def resolve(self, product: str, *, download: DownloadMode | None = None) -> Pds4Product:
        """Retrieve a label and its companions per ``download``, or say why one is absent."""

        policy = self.download if download is None else resolve_download_mode(download)
        relative = self.relative(product)
        result = self.files.resolve(relative, download=policy)
        if result.path is None:
            return Pds4Product(product, relative, None, (), result.reason, relative)
        _, names = _label(result.path)
        paths = [result.path]
        for name in names:
            companion = PurePosixPath(relative).with_name(name).as_posix()
            item = self.files.resolve(companion, download=policy)
            if item.path is None:
                return Pds4Product(
                    product, relative, result.path, tuple(paths), item.reason, companion
                )
            paths.append(item.path)
        return Pds4Product(product, relative, result.path, tuple(paths))

    def fetch(self, product: str, *, download: DownloadMode | None = None) -> Path:
        """Local label with all companions, or :class:`DatasetNotFoundError` with the reason."""

        resolved = self.resolve(product, download=download)
        unit = resolved.missing_unit()
        if unit is not None or resolved.label is None:
            detail = unit.label() if unit is not None else resolved.provider_path
            hint = (
                " Pass download='missing' to retrieve it."
                if resolved.reason == "not_downloaded"
                else ""
            )
            raise DatasetNotFoundError(f"{self.files.base_url}{detail}.{hint}")
        return resolved.label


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
        raise BackendError('Install "sopran[pds]" to read PDS4 arrays') from exc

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


# Shared pieces of the PDS archive missions.


def days_in(time: TimeRange) -> Iterator[tuple[str, TimeRange]]:
    """UTC day labels touched by ``time`` with each day's part of the interval."""

    for label in time.days():
        whole = day(label)
        yield label, TimeRange(max(whole.start, time.start), min(whole.stop, time.stop))


def within(label: str, first: date | str, last: date | str) -> bool:
    """True when the day ``label`` lies in the inclusive coverage ``first..last``."""

    return str(first) <= label <= str(last)


def coverage_note(dataset_id: str, first: date | str, last: date | str) -> str:
    return f"{dataset_id} covers {first} to {last} (UTC days, inclusive)"


def overlaps(coverage: TimeRange | None, time: TimeRange) -> bool:
    return coverage is None or (coverage.start < time.stop and coverage.stop > time.start)


def doc_guide(
    title: str,
    doc_path: str,
    summary: Mapping[str, str],
    *,
    language: str = "ja",
) -> GuidePage:
    """Guide page linking the public documentation page ``doc_path`` in Japanese and English.

    ``summary`` holds a short description per language (``"ja"`` and ``"en"``).
    """

    if language not in _GUIDE_LANGUAGES:
        raise ValueError(f"{title} guide language is not available: {language}")
    urls = public_doc_urls(doc_path)
    link_text = {"ja": "公開ドキュメント", "en": "Documentation"}
    pages = {
        item: f"# {title}\n\n{summary[item]}\n\n{link_text[item]}: [{title}]({urls[item]})\n"
        for item in _GUIDE_LANGUAGES
    }
    return GuidePage(
        title=title,
        markdown=pages[language],
        source=urls[language] or doc_path,
        url=urls[language],
        language=language,
        available_languages=_GUIDE_LANGUAGES,
        translations=pages,
        sources={item: urls[item] or doc_path for item in _GUIDE_LANGUAGES},
        urls=urls,
    )


def code_example(title: str, code: str, *, source: str) -> GuidePage:
    """Example page with runnable code."""

    return GuidePage(title, f"# {title}\n\n```python\n{code.strip()}\n```\n", source)


__all__ = [
    "Pds4Files",
    "Pds4Product",
    "Pds4TableSource",
    "code_example",
    "coverage_note",
    "days_in",
    "doc_guide",
    "label_coverage",
    "overlaps",
    "read_pds4_array",
    "read_pds4_table",
    "utc_field",
    "within",
]
