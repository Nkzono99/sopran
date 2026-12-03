"""Locally downloaded ISRO PRADAN RAMBHA-LP PDS4 tables."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sopran.core.pds4 import read_pds4_table
from sopran.core.sources import register_source

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.core.view import View


@dataclass(frozen=True)
class RambhaLp:
    time: TimeRange | None

    def read_product(
        self,
        label: Path | str,
        *,
        table: str | int = 0,
        utc_field: str | None = None,
        time: TimeRange | None = None,
    ) -> xr.Dataset:
        """Read the labelled measurement or derived table delivered by PRADAN."""

        selected = time or self.time
        if utc_field is None and selected is not None:
            raise ValueError("Specify the UTC field in the RAMBHA-LP label to select a time range")
        data = read_pds4_table(label, table=table, utc=utc_field, time=selected)
        return data.assign_coords(
            site_latitude=((), -69.3741, {"units": "deg"}),
            site_longitude=((), 32.32, {"units": "deg", "positive": "east"}),
        )


class Chandrayaan3:
    """Chandrayaan-3 Vikram lander's RAMBHA Langmuir probe."""

    def __init__(self, *, time: TimeRange | None = None) -> None:
        self.rambha_lp = RambhaLp(time)

    @classmethod
    def from_view(cls, view: View) -> Chandrayaan3:
        return cls(time=view.time)


register_source("chandrayaan3", "sopran.missions.chandrayaan3:Chandrayaan3.from_view")
