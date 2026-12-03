"""Native tables of products read one file (or one day) at a time.

PDS table products (Apollo, LADEE, IM-1, Chandrayaan) keep each source file as
its own ``xarray.Dataset`` because columns, modes and energy tables differ between
files. :class:`SopranTables` carries those tables together with the files they
came from and the availability of the requested interval.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, overload

from sopran.core.availability import Availability, MissingUnit
from sopran.core.pages import InfoPage
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    import xarray as xr


@dataclass(frozen=True)
class SopranTables:
    """Tables of one product in file order, with source files and availability."""

    name: str
    time: TimeRange | None
    tables: tuple[xr.Dataset, ...] = ()
    files: tuple[Path, ...] = ()
    availability: Availability | None = None

    def __len__(self) -> int:
        return len(self.tables)

    def __iter__(self) -> Iterator[xr.Dataset]:
        return iter(self.tables)

    @overload
    def __getitem__(self, index: int) -> xr.Dataset: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[xr.Dataset, ...]: ...

    def __getitem__(self, index: int | slice) -> Any:
        return self.tables[index]

    @property
    def missing(self) -> tuple[MissingUnit, ...]:
        return () if self.availability is None else self.availability.missing

    @property
    def metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "type": type(self).__name__,
            "name": self.name,
            "tables": len(self.tables),
            "source_files": [str(path) for path in self.files],
        }
        if self.time is not None:
            metadata["time_range"] = {"start": self.time.start_iso, "stop": self.time.stop_iso}
        if self.availability is not None:
            metadata["availability"] = self.availability.to_metadata()
        return metadata

    def info(self) -> InfoPage:
        lines = [f"tables: {len(self.tables)}", f"files: {len(self.files)}"]
        if self.time is not None:
            lines.append(f"time: {self.time.start_iso} to {self.time.stop_iso}")
        if self.availability is not None and not self.availability.complete:
            lines.append(f"availability: {self.availability.summary()}")
        return InfoPage(self.name, tuple(lines))


__all__ = ["SopranTables"]
