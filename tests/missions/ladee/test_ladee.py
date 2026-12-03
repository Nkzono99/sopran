from __future__ import annotations

import numpy as np
import pytest

import sopran as spn


def test_ldex_view_uses_ordinal_utc_and_keeps_zero_impacts(tmp_path) -> None:
    store = spn.Store(tmp_path)
    folder = store.raw_path("ladee", "pds-atmospheres", "ldex_bundle", "data_calibrated", "mass")
    folder.mkdir(parents=True)
    label = folder / "impact.xml"
    label.write_text(
        """<Product_Observational xmlns="http://pds.nasa.gov/pds4/pds/v1">
<Identification_Area><logical_identifier>urn:nasa:pds:example:impact</logical_identifier>
<version_id>1.0</version_id></Identification_Area>
<Observation_Area><Time_Coordinates>
<start_date_time>2013-10-24T17:43:38Z</start_date_time>
<stop_date_time>2013-10-24T17:44:00Z</stop_date_time>
</Time_Coordinates></Observation_Area>
<File_Area_Observational><File><file_name>impact.csv</file_name></File>
<Table_Delimited><offset unit="byte">0</offset><records>3</records>
<record_delimiter>Line-Feed</record_delimiter><field_delimiter>Comma</field_delimiter>
<Record_Delimited><fields>2</fields><groups>0</groups>
<Field_Delimited><name>TIME</name><field_number>1</field_number>
<data_type>ASCII_Date_Time_DOY_UTC</data_type></Field_Delimited>
<Field_Delimited><name>MASS</name><field_number>2</field_number>
<data_type>ASCII_Real</data_type><unit>kg</unit>
<Special_Constants><missing_constant>-999</missing_constant></Special_Constants>
</Field_Delimited></Record_Delimited></Table_Delimited></File_Area_Observational>
</Product_Observational>""",
        encoding="ascii",
    )
    (folder / "impact.csv").write_bytes(
        b"2013-297T17:43:38.548,0\n2013-297T17:43:46.120,-999\n2013-297T17:44:00.000,1\n"
    )
    time = spn.period("2013-10-24T17:43:38", "2013-10-24T17:44:00")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")
    tables = view.ladee.ldex.load(product="impact.xml")
    assert tables.availability.complete and len(tables) == 1
    result = tables[0]
    np.testing.assert_array_equal(result.MASS.values, [0, np.nan])
    assert result.time.values[0] == np.datetime64("2013-10-24T17:43:38.548")
    assert result.MASS.attrs["units"] == "kg"
    assert view.ladee.nms.read_product(label).sizes["record"] == 3
    other_day = spn.Project(tmp_path, store=store).view(time=spn.day("2013-10-25"))
    with pytest.raises(spn.DatasetNotFoundError, match="does not overlap"):
        other_day.ladee.nms.read_product(label)
