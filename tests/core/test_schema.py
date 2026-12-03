from __future__ import annotations

import numpy as np
import polars as pl
import pytest
import xarray as xr

import sopran as spn
from sopran.core.schema import InstrumentSchema, VariableSchema
from sopran.missions.kaguya.schema import (
    KAGUYA_LMAG_CONNECTION_SCHEMA,
    KAGUYA_LMAG_SCHEMA,
    KAGUYA_LRS_SCHEMA,
    KAGUYA_ORBIT_SCHEMA,
    KAGUYA_PACE_SCHEMAS,
)


def test_schema_classes_are_exported_from_top_level() -> None:
    assert spn.InstrumentSchema is InstrumentSchema
    assert spn.VariableSchema is VariableSchema


def test_public_kaguya_schema_variables_have_units() -> None:
    schemas = (
        *KAGUYA_PACE_SCHEMAS.values(),
        KAGUYA_LMAG_SCHEMA,
        KAGUYA_ORBIT_SCHEMA,
        KAGUYA_LMAG_CONNECTION_SCHEMA,
        KAGUYA_LRS_SCHEMA,
    )

    missing = [
        f"{schema.mission}.{schema.instrument}.{variable.name}"
        for schema in schemas
        for variable in schema.variables
        if variable.units is None
    ]

    assert missing == []


def test_instrument_schema_exports_machine_readable_metadata() -> None:
    schema = InstrumentSchema(
        mission="artemis",
        instrument="fgm",
        variables=(
            VariableSchema(
                name="magnetic_field",
                dims=("time", "component"),
                units="nT",
                dtype="float64",
                frame="SSE",
                description="Vector magnetic field.",
                aliases=("b",),
            ),
        ),
    )

    assert schema.to_metadata(schema_version="0.1") == {
        "mission": "artemis",
        "instrument": "fgm",
        "schema_version": "0.1",
        "variables": [
            {
                "name": "magnetic_field",
                "dims": ["time", "component"],
                "units": "nT",
                "dtype": "float64",
                "frame": "SSE",
                "description": "Vector magnetic field.",
                "aliases": ["b"],
            }
        ],
    }


def test_instrument_schema_exports_markdown_variable_table() -> None:
    schema = InstrumentSchema(
        mission="artemis",
        instrument="fgm",
        variables=(
            VariableSchema(
                name="magnetic_field",
                dims=("time", "component"),
                units="nT",
                dtype="float64",
                frame="SSE",
                description="Vector magnetic field.",
                aliases=("b",),
            ),
        ),
    )

    assert schema.to_markdown() == "\n".join(
        [
            "# artemis / fgm schema",
            "",
            "| name | dims | units | dtype | frame | time | quality | aliases | description |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            "| magnetic_field | time, component | nT | float64 | SSE |  |  | b | "
            "Vector magnetic field. |",
        ]
    )


def test_validate_schema_accepts_selected_polars_variables() -> None:
    frame = pl.DataFrame(
        {
            "time": ["2008-02-01T00:00:08Z"],
            "energy": [0],
            "counts": [64],
        }
    )

    assert spn.validate_schema(
        frame,
        KAGUYA_PACE_SCHEMAS["ESA1"],
        variables=("counts",),
    ) is frame


def test_validate_schema_rejects_xarray_variable_dim_mismatch() -> None:
    dataset = xr.Dataset(
        data_vars={
            "counts": (("time",), np.array([64])),
        },
        coords={"time": ["2008-02-01T00:00:08Z"]},
    )

    with pytest.raises(spn.SchemaError, match="counts.*dims"):
        spn.validate_schema(
            dataset,
            KAGUYA_PACE_SCHEMAS["ESA1"],
            variables=("counts",),
        )


def test_validate_schema_requires_declared_xarray_attributes() -> None:
    schema = InstrumentSchema(
        mission="test",
        instrument="mag",
        variables=(VariableSchema("magnetic_field", ("time",), "nT", frame="GSE"),),
    )
    data = xr.DataArray(np.zeros(2), dims=("time",), name="magnetic_field")

    with pytest.raises(spn.SchemaError, match="no units attribute"):
        spn.validate_schema(data, schema)
    data.attrs["units"] = "nT"
    with pytest.raises(spn.SchemaError, match="no frame attribute"):
        spn.validate_schema(data, schema)
    data.attrs["frame"] = "GSE"
    assert spn.validate_schema(data, schema) is data


def test_variable_schema_records_time_reference_and_integration() -> None:
    variable = VariableSchema(
        "density",
        ("time",),
        "cm^-3",
        time_scale="UTC",
        time_reference="interval_start",
        integration_seconds=60.0,
        quality="data_quality",
    )

    assert variable.time_label() == "UTC, interval_start, 60 s"
    assert variable.to_metadata()["integration_seconds"] == 60.0
    with pytest.raises(ValueError, match="time_reference"):
        VariableSchema("x", ("time",), time_reference="middle")  # type: ignore[arg-type]


def test_validate_schema_rejects_polars_dtype_mismatch() -> None:
    schema = InstrumentSchema(
        mission="kaguya",
        instrument="esa1",
        variables=(
            VariableSchema(
                name="counts",
                dims=("time",),
                dtype="uint64",
            ),
        ),
    )
    frame = pl.DataFrame({"counts": [64]})

    with pytest.raises(spn.SchemaError, match="counts.*dtype"):
        spn.validate_schema(frame, schema)


def test_validate_schema_rejects_xarray_frame_mismatch() -> None:
    schema = InstrumentSchema(
        mission="artemis",
        instrument="fgm",
        variables=(
            VariableSchema(
                name="magnetic_field",
                dims=("time", "component"),
                frame="SSE",
            ),
        ),
    )
    dataset = xr.Dataset(
        data_vars={
            "magnetic_field": (
                ("time", "component"),
                np.array([[1.0, 2.0, 3.0]]),
                {"frame": "GSE"},
            ),
        },
        coords={"time": ["2011-07-01T00:00:00Z"], "component": ["x", "y", "z"]},
    )

    with pytest.raises(spn.SchemaError, match="magnetic_field.*frame"):
        spn.validate_schema(dataset, schema)


def test_validate_schema_rejects_xarray_units_mismatch() -> None:
    schema = InstrumentSchema(
        mission="artemis",
        instrument="fgm",
        variables=(
            VariableSchema(
                name="magnetic_field",
                dims=("time", "component"),
                units="nT",
            ),
        ),
    )
    dataset = xr.Dataset(
        data_vars={
            "magnetic_field": (
                ("time", "component"),
                np.array([[1.0, 2.0, 3.0]]),
                {"units": "T"},
            ),
        },
        coords={"time": ["2011-07-01T00:00:00Z"], "component": ["x", "y", "z"]},
    )

    with pytest.raises(spn.SchemaError, match="magnetic_field.*units"):
        spn.validate_schema(dataset, schema)
