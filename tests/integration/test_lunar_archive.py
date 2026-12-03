import io
from zipfile import ZipFile

import numpy as np
import pytest

import sopran as spn
from sopran.core import archive
from sopran.maps import RasterLayer


def test_diviner_loads_local_time_slice_across_equator_and_longitude_wrap(tmp_path):
    store = spn.Store(tmp_path)
    region = spn.Region(lon=(359.5, 0.5), lat=(-0.5, 0.5))
    view = spn.Project(tmp_path, store=store).view(region=region, download="never")
    temperature = view.moon.surface_temperature
    assert view.moon.map("surface_temperature") is temperature
    plan = temperature.plan(local_time_hours=0.4)
    assert plan.parameters["local_time_bounds_hours"] == (0.25, 0.5)
    expected_files = (
        "global_cumul_avg_cyl_10s00s_002.tab",
        "global_cumul_avg_cyl_00n10n_002.tab",
    )
    assert tuple(url.rsplit("/", 1)[1] for url in plan.parameters["remote_files"]) == expected_files

    for name, lat, value in zip(expected_files, (-0.25, 0.25), (100.0, 102.0), strict=True):
        path = store.raw_path("moon", "pds-diviner", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        unavailable = -9998 if lat < 0 else -9999
        path.write_text(
            "clon,clat,ltim,tbol\n"
            f"-0.25,{lat},0.12,500\n"
            f"-0.25,{lat},0.38,{value}\n"
            f"0.25,{lat},0.38,{unavailable}\n"
            f"0.75,{lat},0.38,-130\n",
            encoding="ascii",
        )
    data = temperature.load(local_time_hours=0.4)
    assert data.units == "K"
    np.testing.assert_array_equal(data.lon, [-0.25, 0.25])
    np.testing.assert_array_equal(data.values, [[100.0, np.nan], [102.0, np.nan]])
    assert data.metadata["lon_domain"] == "-180_180"
    assert data.metadata["local_time_hours"] == 0.375
    assert len(data.metadata["source_files"]) == 2
    cropped = temperature.load(
        local_time_hours=0.4, region=spn.Region(lon=(359.9, 0.9), lat=(0, 0.5))
    )
    np.testing.assert_array_equal(cropped.lon, [0.25, 0.75])
    assert np.isnan(cropped.sample(lon=359.95, lat=0.25))
    assert cropped.sample(lon=0.75, lat=0.25) == -130


def test_diviner_keeps_regular_longitude_spacing_across_both_cuts(tmp_path):
    store = spn.Store(tmp_path)
    region = spn.Region(lon=(179.6, 0.4), lat=(0, 0.5))
    temperature = (
        spn.Project(tmp_path, store=store)
        .view(region=region, download="never")
        .moon.surface_temperature
    )
    path = store.raw_path("moon", "pds-diviner", "global_cumul_avg_cyl_00n10n_002.tab")
    path.parent.mkdir(parents=True)
    selected = [0.25, *np.arange(179.75, 360, 0.5)]
    rows = "".join(f"{(lon + 180) % 360 - 180},0.25,0.38,100\n" for lon in selected)
    path.write_text(f"clon,clat,ltim,tbol\n{rows}", encoding="ascii")

    data = temperature.load(local_time_hours=0.4)
    np.testing.assert_array_equal(data.lon, np.arange(0.25, 360, 0.5))
    assert np.isfinite(data.values).sum() == len(selected)
    assert np.isnan(data.sample(lat=0.25, lon=90.25))
    assert data.sample(lat=0.25, lon=200.25) == 100
    west = temperature.load(local_time_hours=0.4, region=spn.Region(lon=(180, 0.4), lat=(0, 0.5)))
    np.testing.assert_array_equal(west.lon, np.arange(-179.75, 0.5, 0.5))
    assert np.isfinite(west.values).all()


@pytest.mark.parametrize(
    ("lon", "domain", "samples"),
    [([179.25, 179.75], "-180_180", [180, -180]), ([359.25, 359.75], "0_360", [0, 360])],
)
def test_raster_samples_equivalent_longitudes_at_the_cut(lon, domain, samples):
    layer = RasterLayer(
        [[101, 102]],
        lat=[0.25],
        lon=lon,
        lon_domain=domain,
        product="temperature",
        variable="temperature",
        source="fixture",
    )
    np.testing.assert_array_equal(layer.sample(lat=0.25, lon=samples), [102, 102])


def test_blue_ghost_uses_fractional_utc_and_published_field_units(tmp_path):
    store = spn.Store(tmp_path)
    time = spn.period("2025-03-03T18:55:39.900", "2025-03-03T18:55:40")
    lms = spn.Project(tmp_path, store=store).view(time=time, download="never").blue_ghost.lms
    path = store.raw_path("blue_ghost", "pds-ppi", "data_cal_mag", "SCI", "lms_MAG_20250303_1.csv")
    path.parent.mkdir(parents=True)
    path.write_text(
        "Unix_Time,Year,Month,Day,Hour,Minute,Second,B_E_[nT],B_N_[nT],B_U_[nT]\n"
        "1741028140,2025,3,3,18,55,39.9844,-60,0,30\n"
        "1741028141,2025,3,3,18,55,40.9843,-61,1,31\n",
        encoding="ascii",
    )
    data = lms.magnetic_field.load().to_xarray()
    assert data.attrs["units"] == "nT"
    assert data.component.values.tolist() == ["east", "north", "up"]
    assert data.time.values[0] == np.datetime64("2025-03-03T18:55:39.984400000")
    np.testing.assert_array_equal(data.values, [[-60, 0, 30]])
    assert lms.electric_field.schema().units == "mV/m"
    assert lms.electric_field.plan().urls[0].endswith("lms_DiffE_20250303_1.csv")
    assert lms.electric_field.load().to_xarray().shape == (0, 2)
    with pytest.raises(spn.DatasetNotFoundError):
        lms.electric_field.load(missing="error")
    partial = spn.period("2025-03-02T23:59", "2025-03-03T18:55:40")
    assert len(lms.magnetic_field.plan(partial).urls) == 1
    with pytest.warns(UserWarning, match="2025-03-02"):
        assert lms.magnetic_field.load(partial, missing="warn").to_xarray().sizes["time"] == 1


def test_archive_keeps_existing_file_on_short_download(tmp_path, monkeypatch):
    class Response(io.BytesIO):
        headers = {"Content-Length": "6"}

    monkeypatch.chdir(tmp_path)
    store = spn.Store("data")
    files = archive.ArchiveFiles(store, "moon", "test-archive", "https://example.com/")
    path = files.path("test.tab")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"old")
    monkeypatch.setattr(archive, "urlopen", lambda *a, **kw: Response(b"bad"))
    with pytest.raises(spn.DownloadError, match="Incomplete archive download"):
        files.fetch("test.tab", download="always")
    assert path.read_bytes() == b"old"
    monkeypatch.setattr(archive, "urlopen", lambda *a, **kw: Response(b"valid!"))
    assert files.fetch("test.tab", download="always") == path
    relative = path.relative_to(store.raw_path())
    assert store.raw_file(relative).manifest()["download_url"] == "https://example.com/test.tab"


def test_sara_catalog_and_native_matrix_preserve_product_and_utc(tmp_path):
    store = spn.Store(tmp_path)
    time = spn.period("2009-03-09T04:34:48", "2009-03-09T04:34:50")
    view = spn.Project(tmp_path, store=store).view(time=time, download="never")
    swim = view.chandrayaan1.sara.swim
    assert swim.load() == ()
    with pytest.raises(spn.DatasetNotFoundError, match="Missing SARA product catalog"):
        swim.load(missing="error")
    dataset = swim.plan().parameters["archive_dataset"]
    product = "SARA_SWIM_01CM_43_R01459_01"
    qualified = f"{dataset}:DATA:{product}"
    path = store.raw_path("chandrayaan1", "esa-psa", dataset, f"{product}_1.0.zip")
    path.parent.mkdir(parents=True)
    start_jd = 2440587.5 + time.start.timestamp() / 86400
    stop_jd = 2440587.5 + time.stop.timestamp() / 86400
    catalog = path.parent / "catalog.csv"
    catalog.write_text(
        "obs_id,granule_uid,time_min,time_max,label_url\n"
        f"{qualified},{qualified}::1.0,{start_jd},{stop_jd},"
        f"https://psa.esa.int/DATA/{product}.LBL\n",
        encoding="ascii",
    )
    label = f"""
PDS_VERSION_ID = PDS3
FILE_NAME = "{product}.TAB"
FILE_RECORDS = 2
INTERCHANGE_FORMAT = ASCII
PRODUCT_ID = "{product}"
ORBIT_NUMBER = 1459
DATA_QUALITY_ID = "43"
OBJECT = SWIM_ARRAY
  OBJECT = COLLECTION
    OBJECT = ELEMENT
      NAME = "UTC_TIME"
    END_OBJECT = ELEMENT
    OBJECT = ELEMENT
      NAME = "SUB_SPACECRAFT_LATITUDE"
    END_OBJECT = ELEMENT
    OBJECT = ELEMENT
      NAME = "INTEGRATION_CYCLES"
    END_OBJECT = ELEMENT
    OBJECT = SCALING_ARRAY
      AXIS_ITEMS = (1,2)
      AXIS_NAME = ("E","X")
    END_OBJECT = SCALING_ARRAY
    OBJECT = DATA_ARRAY
      AXIS_ITEMS = (2,2)
      AXIS_NAME = ("E","M")
    END_OBJECT = DATA_ARRAY
  END_OBJECT = COLLECTION
END_OBJECT = SWIM_ARRAY
END
"""
    with ZipFile(path, "w") as bundle:
        bundle.writestr(f"{dataset}/DATA/{product}.LBL", label)
        bundle.writestr(
            f"{dataset}/DATA/{product}.TAB",
            "2009-03-09T04:34:48.743,-1E32,1,0,2,4,0,6,7\r\n"
            "2009-03-09T04:34:50.000,31,1,0,2,4,1,6,7\r\n",
        )
    (observation,) = swim.load(missing="error")
    assert observation.product_id == product
    assert observation.quality_id == "43"
    counts = observation.accumulation_counts.to_xarray()
    assert counts.attrs["pds_axis_names"] == ("E", "M")
    assert counts.attrs["pds_axis_lengths"] == (2, 2)
    np.testing.assert_array_equal(counts.values, [[4, 0, 6, 7]])
    assert np.isnan(counts.subspacecraft_lat_deg.item())
    assert counts.integration_cycles.item() == 1
    np.testing.assert_array_equal(observation.scaling_counts.to_xarray().values, [[0, 2]])


def test_cena_counter_mode_has_no_scaling_matrix(tmp_path):
    product = "SARA_CENA_03UN_43_R00353_01"
    path = tmp_path / f"{product}.zip"
    label = f"""
PDS_VERSION_ID = PDS3
FILE_NAME = "{product}.TAB"
FILE_RECORDS = 1
INTERCHANGE_FORMAT = ASCII
PRODUCT_ID = "{product}"
ORBIT_NUMBER = 353
DATA_QUALITY_ID = "43"
OBJECT = CENA_ARRAY
  OBJECT = COLLECTION
    OBJECT = ELEMENT
      NAME = "UTC_TIME"
    END_OBJECT = ELEMENT
    OBJECT = DATA_ARRAY
      AXIS_ITEMS = (1,1,55)
      AXIS_NAME = ("E","M","COUNTER")
    END_OBJECT = DATA_ARRAY
  END_OBJECT = COLLECTION
END_OBJECT = CENA_ARRAY
END
"""
    recorded_counts = list(range(55))
    row = ",".join(["2008-12-08T12:15:42.931", *map(str, recorded_counts)])
    with ZipFile(path, "w") as bundle:
        bundle.writestr(f"DATA/{product}.LBL", label)
        bundle.writestr(f"DATA/{product}.TAB", row + "\r\n")

    observation = spn.chandrayaan1.sara.cena.read_product(path)
    scaling = observation.scaling_counts.to_xarray()
    assert scaling.shape == (1, 0)
    assert scaling.attrs["pds_axis_lengths"] == ()
    np.testing.assert_array_equal(
        observation.accumulation_counts.to_xarray().values, [recorded_counts]
    )
