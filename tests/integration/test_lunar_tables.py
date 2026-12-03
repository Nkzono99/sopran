"""Read labelled lunar observations through their public View endpoints."""

from pathlib import Path

import numpy as np
import pytest

import sopran as spn


def _write_table(label: Path, first_day: str) -> None:
    label.parent.mkdir(parents=True, exist_ok=True)
    label.with_suffix(".csv").write_text(
        f"{first_day}T01:00:00Z,0\n{first_day}T01:00:01Z,-999\n{first_day}T01:00:02Z,1\n",
        encoding="ascii",
    )
    label.write_text(
        f"""<Product_Observational xmlns="http://pds.nasa.gov/pds4/pds/v1">
<Identification_Area><logical_identifier>urn:nasa:pds:example:table</logical_identifier>
<version_id>1.0</version_id></Identification_Area><Observation_Area><Time_Coordinates>
<start_date_time>{first_day}T01:00:00Z</start_date_time>
<stop_date_time>{first_day}T01:00:02Z</stop_date_time></Time_Coordinates></Observation_Area>
<File_Area_Observational><File><file_name>{label.stem}.csv</file_name></File>
<Table_Delimited><offset unit="byte">0</offset><records>3</records>
<record_delimiter>Line-Feed</record_delimiter><field_delimiter>Comma</field_delimiter>
<Record_Delimited><fields>2</fields><groups>0</groups><Field_Delimited>
<name>EPOCH</name><field_number>1</field_number><data_type>ASCII_Date_Time_YMD_UTC</data_type>
</Field_Delimited><Field_Delimited><name>current</name><field_number>2</field_number>
<data_type>ASCII_Real</data_type><unit>A</unit><Special_Constants>
<missing_constant>-999</missing_constant></Special_Constants></Field_Delimited>
</Record_Delimited></Table_Delimited></File_Area_Observational></Product_Observational>""",
        encoding="ascii",
    )


@pytest.mark.parametrize("mission,date", [("apollo", "1971-11-10"), ("chandrayaan3", "2023-08-25")])
def test_lander_table_keeps_utc_zero_fill_and_units(tmp_path, mission, date):
    span = spn.period(f"{date}T01:00:00", f"{date}T01:00:02")
    view = spn.Project(tmp_path, store=spn.Store(tmp_path)).view(time=span, download="never")
    if mission == "apollo":
        endpoint = view.apollo.sws
        assert endpoint.load().availability.reason_counts() == {"not_downloaded": 1}
        label = tmp_path / endpoint.plan().files[0].raw_path
        _write_table(label, date)
        assert all(f.status == "local" for f in endpoint.plan().files)
        tables = endpoint.load(missing="error")
        assert tables.availability.complete and len(tables) == 1
        result = tables[0]
    else:
        endpoint = view.chandrayaan3.rambha_lp
        assert endpoint.plan().files[0].status == "manual"
        with pytest.raises(spn.DatasetNotFoundError, match="manual_acquisition"):
            endpoint.load()
        label = tmp_path / "local.xml"
        _write_table(label, date)
        assert endpoint.plan(label).files[0].status == "local"
        result = endpoint.load(label=label, utc_field="EPOCH")
    np.testing.assert_array_equal(result.current.values, [0, np.nan])
    assert result.current.attrs["units"] == "A"
    assert result.time.values[0] == np.datetime64(f"{date}T01:00:00")
    assert result.site_longitude.attrs["units"] == "deg"
