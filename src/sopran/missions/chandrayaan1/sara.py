"""Read the ASCII EDR tables packaged by ESA PSA for SWIM and CENA."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from importlib import import_module
from math import prod
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd

from sopran.core.data import SopranArray
from sopran.core.errors import DecodeError
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.core.time import TimeRange

if TYPE_CHECKING:
    from numpy.typing import NDArray

Sensor = Literal["swim", "cena"]

_SCALING = VariableSchema(
    "scaling_counts",
    ("time", "scaling_bin"),
    "count",
    description="SARA EDR scaling matrix values in archive column order.",
)
_ACCUMULATION = VariableSchema(
    "accumulation_counts",
    ("time", "accumulation_bin"),
    "count",
    description="SARA EDR accumulation matrix values in archive column order.",
)
SWIM_SCHEMA = InstrumentSchema("chandrayaan1", "sara.swim", (_SCALING, _ACCUMULATION))
CENA_SCHEMA = InstrumentSchema("chandrayaan1", "sara.cena", (_SCALING, _ACCUMULATION))
_COORDINATES = {
    "subspacecraft_lon_deg": ("SUB_SPACECRAFT_LONGITUDE", "deg"),
    "subspacecraft_lat_deg": ("SUB_SPACECRAFT_LATITUDE", "deg"),
    "altitude_km": ("SPACECRAFT_ALTITUDE", "km"),
    "compression_mode": ("COMPRESSION_MODE", "1"),
}


@dataclass(frozen=True)
class SaraObservation:
    """The native matrices of one PDS3 EDR product, sharing its UTC samples."""

    product_id: str
    orbit: int
    quality_id: str
    scaling_counts: SopranArray
    accumulation_counts: SopranArray


def read_product(path: Path, sensor: Sensor, time: TimeRange | None = None) -> SaraObservation:
    """Read an ESA product ZIP from disk, including its PDS3 label and native bin layout."""
    import xarray as xr

    pvl = import_module("pvl")
    try:
        with ZipFile(path) as package:
            labels = [
                name
                for name in package.namelist()
                if "DATA" in PurePosixPath(name).parts
                and PurePosixPath(name).name.startswith(f"SARA_{sensor.upper()}_")
                and name.endswith(".LBL")
            ]
            if len(labels) != 1:
                raise ValueError("Expected one SARA DATA label")
            label_path = PurePosixPath(labels[0])
            label = pvl.loads(package.read(labels[0]).decode("ascii"))
            table_name = label["FILE_NAME"]
            if (
                label["INTERCHANGE_FORMAT"] != "ASCII"
                or table_name != label_path.with_suffix(".TAB").name
            ):
                raise ValueError("Expected a detached ASCII SARA table")
            record = label[f"{sensor.upper()}_ARRAY"]["COLLECTION"]
            fields = tuple(element["NAME"] for element in record.getall("ELEMENT"))
            with package.open(label_path.with_suffix(".TAB").as_posix()) as table:
                rows = [row.rstrip(b"\r\n").split(b",") for row in table]
        if len(rows) != int(label["FILE_RECORDS"]):
            raise ValueError("Record count differs from the PDS label")

        scaling = record.get("SCALING_ARRAY")
        accumulation = record["DATA_ARRAY"]
        scaling_axes = tuple(scaling["AXIS_NAME"]) if scaling is not None else ()
        scaling_lengths = tuple(scaling["AXIS_ITEMS"]) if scaling is not None else ()
        scaling_size = prod(scaling_lengths) if scaling is not None else 0
        boundary = len(fields) + scaling_size
        expected = boundary + prod(accumulation["AXIS_ITEMS"])
        if any(len(row) != expected for row in rows):
            raise ValueError("Record column count differs from the PDS label")
        utc = pd.to_datetime(
            [row[fields.index("UTC_TIME")].strip().decode("ascii") for row in rows],
            format="ISO8601",
            utc=True,
        )
        if len(utc) == 0 or utc.hasnans:
            raise ValueError("A record has no valid observation time")
        selection = np.ones(len(utc), dtype=bool)
        if time is not None:
            selection = (utc >= pd.Timestamp(time.start)) & (utc < pd.Timestamp(time.stop))
        result_time = time or TimeRange(
            utc.min().to_pydatetime(),
            utc.max().to_pydatetime() + timedelta(microseconds=1),
        )
        times = utc[selection].to_numpy(dtype="datetime64[ns]")
        selected = [row for row, keep in zip(rows, selection, strict=True) if keep]

        coords: dict[str, object] = {"time": ("time", times, {"long_name": "Measurement start"})}
        cycle_field = "INTEGRATION_CYCLES" if sensor == "swim" else "CYCLES"
        coordinate_fields = {**_COORDINATES, "integration_cycles": (cycle_field, "1")}
        for name, (field, units) in coordinate_fields.items():
            if field in fields:
                data = np.array([row[fields.index(field)] for row in selected], dtype=float)
                coords[name] = ("time", np.where(data == -1e32, np.nan, data), {"units": units})
        product_id = str(label["PRODUCT_ID"])
        quality = str(label["DATA_QUALITY_ID"])
        orbit = int(label["ORBIT_NUMBER"])
        attributes = {
            "product_id": product_id,
            "quality_id": quality,
            "orbit": orbit,
            "time_scale": "UTC",
            "label_member": label_path.as_posix(),
            "table_member": label_path.with_suffix(".TAB").as_posix(),
        }
        scaling_counts = _values(selected, slice(len(fields), boundary), scaling_size)
        counts = _values(selected, slice(boundary, expected), expected - boundary)
    except (BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise DecodeError(f"Invalid {sensor.upper()} EDR product {path.name}: {exc}") from exc

    def as_array(
        schema: VariableSchema,
        values: NDArray[np.float64],
        axes: tuple[str, ...],
        lengths: tuple[int, ...],
    ) -> SopranArray:
        array = xr.DataArray(
            values,
            dims=schema.dims,
            coords={**coords, schema.dims[1]: np.arange(values.shape[1])},
            name=schema.name,
            attrs={
                **attributes,
                "units": schema.units,
                "description": schema.description,
                "pds_axis_names": axes,
                "pds_axis_lengths": lengths,
            },
        )
        return SopranArray(
            name=schema.name, time=result_time, schema=schema, files=(path,), xr=array
        )

    return SaraObservation(
        product_id,
        orbit,
        quality,
        as_array(_SCALING, scaling_counts, scaling_axes, scaling_lengths),
        as_array(
            _ACCUMULATION,
            counts,
            tuple(accumulation["AXIS_NAME"]),
            tuple(accumulation["AXIS_ITEMS"]),
        ),
    )


def _values(rows: list[list[bytes]], columns: slice, size: int) -> NDArray[np.float64]:
    values = np.asarray([row[columns] for row in rows], dtype=np.float64).reshape(len(rows), size)
    return np.where(values == -1e32, np.nan, values)
