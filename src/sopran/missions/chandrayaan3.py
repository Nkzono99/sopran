"""Locally downloaded ISRO PRADAN RAMBHA-LP PDS4 tables."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sopran.core.errors import DatasetNotFoundError
from sopran.core.pages import ProductDocumentation
from sopran.core.pds4 import read_pds4_table
from sopran.core.plan import LoadPlan, PlannedFile
from sopran.core.schema import InstrumentSchema
from sopran.core.sources import register_source

if TYPE_CHECKING:
    import xarray as xr

    from sopran.core.time import TimeRange
    from sopran.core.view import View


@dataclass(frozen=True)
class RambhaLp(ProductDocumentation):
    time: TimeRange | None
    title = "Chandrayaan-3 RAMBHA-LP"
    docs_path = "data/lunar-observations/"
    description = "Langmuir probe tables with columns and units supplied by the PDS4 label."
    example_code = "plan = spn.chandrayaan3.rambha_lp.plan()"

    def schema(self) -> InstrumentSchema:
        # Each supplied product label defines its own native columns.
        return InstrumentSchema("chandrayaan3", "rambha_lp", ())

    def plan(
        self,
        label: Path | str | None = None,
        *,
        time: TimeRange | None = None,
        table: str | int = 0,
        utc_field: str | None = None,
    ) -> LoadPlan:
        path = Path(label) if label is not None else None
        entry = PlannedFile(
            path.name if path else "PRADAN PDS4 label",
            "local" if path and path.is_file() else "manual",
            role="label",
            note="Download the label and detached table from PRADAN.",
        )
        return LoadPlan(
            "chandrayaan3.rambha_lp",
            time or self.time,
            (entry,),
            {"table": table, "utc_field": utc_field},
        )

    def load(
        self,
        time: TimeRange | None = None,
        *,
        label: Path | str | None = None,
        table: str | int = 0,
        utc_field: str | None = None,
    ) -> xr.Dataset:
        if label is None or not Path(label).is_file():
            raise DatasetNotFoundError(
                "chandrayaan3.rambha_lp: manual_acquisition. Pass label= with the "
                "local PRADAN XML and place its detached table alongside."
            )
        return self.read_product(label, table=table, time=time, utc_field=utc_field)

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


class Chandrayaan3(ProductDocumentation):
    """Chandrayaan-3 Vikram lander's RAMBHA Langmuir probe."""

    title = "Chandrayaan-3"
    docs_path = RambhaLp.docs_path
    description = RambhaLp.description
    example_code = RambhaLp.example_code

    def endpoints(self) -> dict[str, RambhaLp]:
        return {"rambha_lp": self.rambha_lp}

    def __init__(self, *, time: TimeRange | None = None) -> None:
        self.rambha_lp = RambhaLp(time)

    @classmethod
    def from_view(cls, view: View) -> Chandrayaan3:
        return cls(time=view.time)


register_source("chandrayaan3", "sopran.missions.chandrayaan3:Chandrayaan3.from_view")
