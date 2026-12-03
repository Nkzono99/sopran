from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import sopran as spn
from sopran import Store
from sopran.core import archive as kaguya_files
from sopran.core.coverage import coverage_variant_id
from sopran.core.errors import DatasetNotFoundError, DownloadError
from sopran.core.store import TEMP_MARKER
from sopran.missions.kaguya import Kaguya, normalize_sensors
from sopran.missions.kaguya.data import KaguyaESA1Data
from sopran.missions.kaguya.pace import PaceData, PaceRecord
from sopran.missions.kaguya.schema import KAGUYA_ESA1_SCHEMA


class DownloadResponse(BytesIO):
    def __init__(self, data: bytes, *, fail: bool = False):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}
        self.fail = fail

    def read(self, size=-1):
        if self.fail and self.tell():
            raise OSError("network interrupted")
        return super().read(size)


def test_normalize_sensors_accepts_spedas_ids_and_names() -> None:
    assert normalize_sensors([0, "ESA-S2", "lmag", "esa1"]) == ["ESA1", "ESA2", "LMAG"]


def test_kaguya_esa1_query_builds_public_pbf_paths(tmp_path) -> None:
    kaguya = Kaguya(store=Store(tmp_path / "store"))

    paths = kaguya.esa1.provider_paths(spn.period("2008-01-01", "2008-01-03"))

    assert paths == [
        "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz",
        "sln-l-pace-3-pbf1-v3.0/20080102/data/IPACE_PBF1_080102_ESA1_V003.dat.gz",
    ]


def test_kaguya_esa1_calibration_loads_local_store_tables(tmp_path) -> None:
    store = Store(tmp_path / "store")
    root = store.raw_path("kaguya", "kyoto-u-kaguya-pace-calibration")
    fov_file = root / "public/FOV_ANGLE_070726/ESAS1/esas1-ch_angle"
    info_file = (
        root / "public/Kaguya_MAP_PACE_information/ESA-S1_ENE_POL_AZ_GFACTOR_4X16_20090828.dat"
    )
    fov_file.parent.mkdir(parents=True)
    info_file.parent.mkdir(parents=True)
    fov_file.write_text("AZ AZ64 AZ16\n3 22.5 67.5\n", encoding="utf-8")
    info_file.write_text(
        "\n".join(
            [
                "RAM ENE POL AZ ENERGY POLAR AZIMUTH GFACTOR ENE_SQNO POL_SQNO",
                "0 1 2 3 0.25 -12.5 90.0 4.5 6 7",
            ]
        ),
        encoding="utf-8",
    )

    kg = Kaguya(store=store)

    assert kg.esa1.calibration_remote_files()[:2] == [
        "public/FOV_ANGLE_070726/ESAS1/esas1-ch_angle",
        "public/FOV_ANGLE_070726/ESAS1/esas1-pol_angle-RAM0",
    ]
    assert kg.esa1.calibration_files(download="never") == [fov_file, info_file]

    calibration = kg.esa1.load_calibration(download="never")

    assert calibration.coverage("ESA1") == {"fov": True, "info": True}
    assert calibration.fov[0]["az64"][3] == pytest.approx(22.5)
    assert calibration.info[0]["gfactor_4x16"][0, 1, 2, 3] == pytest.approx(4.5)


def test_kaguya_calibration_reads_shared_raw_without_contacting_provider(tmp_path) -> None:
    shared = Store(tmp_path / "shared")
    store = Store(tmp_path / "local", shared_raw_root=shared.raw_path())
    kg = Kaguya(store=store)
    remote_file = kg.esa1.calibration_remote_files()[0]
    parts = ("kaguya", "kyoto-u-kaguya-pace-calibration", *remote_file.split("/"))
    table = shared.raw_path(*parts)
    table.parent.mkdir(parents=True)
    table.write_text("AZ AZ64 AZ16\n3 22.5 67.5\n", encoding="utf-8")

    assert kg.esa1.calibration_files(download="never") == [store.raw_path(*parts)]
    calibration = kg.esa1.load_calibration(download="never")
    assert calibration.fov[0]["az64"][3] == pytest.approx(22.5)
    assert table.read_text(encoding="utf-8") == "AZ AZ64 AZ16\n3 22.5 67.5\n"


def test_kaguya_calibration_resolves_tables_from_public_fallback_root(tmp_path) -> None:
    fallback = tmp_path / "legacy" / "public"
    fov_file = fallback / "FOV_ANGLE_070726/ESAS2/esas2-ch_angle"
    info_file = fallback / "Kaguya_MAP_PACE_information/ESA-S2_ENE_POL_AZ_GFACTOR_4X16_20090828.dat"
    fov_file.parent.mkdir(parents=True)
    info_file.parent.mkdir(parents=True)
    fov_file.write_text("AZ AZ64 AZ16\n3 22.5 67.5\n", encoding="utf-8")
    info_file.write_text(
        "\n".join(
            [
                "RAM ENE POL AZ ENERGY POLAR AZIMUTH GFACTOR ENE_SQNO POL_SQNO",
                "0 1 2 3 0.25 -12.5 90.0 4.5 6 7",
            ]
        ),
        encoding="utf-8",
    )
    kg = Kaguya(
        store=Store(tmp_path / "store"),
        fallback_roots=(fallback,),
        download="never",
    )

    paths = kg.esa2.calibration_files()
    calibration = kg.esa2.load_calibration()

    assert paths == [fov_file, info_file]
    assert calibration.coverage("ESA2") == {"fov": True, "info": True}


def test_kaguya_esa1_calibration_download_registers_raw_manifest(
    tmp_path,
    monkeypatch,
) -> None:
    def fake_urlopen(url, *, timeout):
        assert timeout > 0
        return DownloadResponse(f"downloaded from {url}\n".encode())

    monkeypatch.setattr(kaguya_files, "urlopen", fake_urlopen)
    store = Store(tmp_path / "store")
    kg = Kaguya(store=store, download="missing")

    paths = kg.esa1.calibration_files()

    assert len(paths) == 11
    first = paths[0]
    manifest = (first.with_name(f"{first.name}.sopran.json")).read_text(encoding="utf-8")
    assert "kyoto-u-kaguya-pace-calibration" in manifest
    assert "public/FOV_ANGLE_070726/ESAS1/esas1-ch_angle" in manifest
    assert "http://step0ku.kugi.kyoto-u.ac.jp/~haraday/data/kaguya/" in manifest


def test_kaguya_time_filter_handles_string_times_with_subsecond_range() -> None:
    from sopran.core.time import _filter_polars_time

    time = spn.period("2008-01-01T00:00:00Z", "2008-01-01T00:00:00.000001Z")
    frame = pl.DataFrame({"time": ["2008-01-01T00:00:00Z"], "value": [1.0]})

    assert _filter_polars_time(frame, time).to_dicts() == [
        {"time": "2008-01-01T00:00:00Z", "value": 1.0}
    ]


def test_kaguya_time_filter_handles_timezone_aware_polars_datetime() -> None:
    from sopran.core.time import _filter_polars_time

    time = spn.period("2008-01-01T00:00:00Z", "2008-01-01T00:00:01Z")
    frame = pl.DataFrame(
        {
            "time": pl.Series(
                [datetime(2008, 1, 1, 0, 0, tzinfo=UTC)],
                dtype=pl.Datetime("us", "UTC"),
            ),
            "value": [1.0],
        }
    )

    assert _filter_polars_time(frame, time).select("value").to_series().to_list() == [1.0]


def test_kaguya_time_filter_handles_polars_date_with_subday_range() -> None:
    from datetime import date

    from sopran.core.time import _filter_polars_time

    time = spn.period("2008-01-01T12:00:00Z", "2008-01-01T13:00:00Z")
    frame = pl.DataFrame(
        {
            "time": pl.Series([date(2008, 1, 1), date(2008, 1, 2)], dtype=pl.Date),
            "value": [1.0, 2.0],
        }
    )

    assert _filter_polars_time(frame, time).select("value").to_series().to_list() == [1.0]


def test_kaguya_lmag_query_builds_nominal_and_optional_paths(tmp_path) -> None:
    kaguya = Kaguya(store=Store(tmp_path / "store"))

    paths = kaguya.lmag.provider_paths(spn.day("2008-11-01"))

    assert paths == [
        "sln-l-lmag-3-mag-ts-v1.0/nominal/20081101/data/MAG_TS20081101.dat",
        "sln-l-lmag-3-mag-ts-v1.0/optional/20081101/data/MAG_TSOP20081101.dat",
    ]


def test_kaguya_query_resolves_existing_files_from_fallback_cache(tmp_path) -> None:
    store = Store(tmp_path / "store")
    fallback = tmp_path / "legacy_public"
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    cached = fallback / remote_file
    cached.parent.mkdir(parents=True)
    cached.write_text("cached", encoding="utf-8")

    kaguya = Kaguya(store=store, fallback_roots=[fallback])

    files = list(kaguya.esa1.retrieve(spn.day("2008-01-01"), download="never").files)

    assert files == [cached]


def test_kaguya_query_download_never_omits_missing_files(tmp_path) -> None:
    kaguya = Kaguya(store=Store(tmp_path / "store"))

    files = list(kaguya.esa1.retrieve(spn.day("2008-01-01"), download="never").files)

    assert files == []


def test_kaguya_defaults_to_missing_download_policy(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("SOPRAN_DOWNLOAD_MODE", raising=False)
    monkeypatch.delenv("SOPRAN_OFFLINE", raising=False)

    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    assert kg.download == "missing"


def test_period_is_half_open_and_available_from_top_level() -> None:
    time = spn.period("2008-02-01", "2008-02-02")

    assert time.start_iso == "2008-02-01T00:00:00Z"
    assert time.stop_iso == "2008-02-02T00:00:00Z"
    assert time.days() == ["2008-02-01"]


def test_period_iso_preserves_subsecond_precision_when_needed() -> None:
    time = spn.period("2008-02-01T00:00:00Z", "2008-02-01T00:00:00.000001Z")

    assert time.start_iso == "2008-02-01T00:00:00Z"
    assert time.stop_iso == "2008-02-01T00:00:00.000001Z"


def test_day_month_and_year_helpers_return_half_open_periods() -> None:
    assert spn.day("2008-02-01").days() == ["2008-02-01"]

    month = spn.month("2008-02")
    assert month.start_iso == "2008-02-01T00:00:00Z"
    assert month.stop_iso == "2008-03-01T00:00:00Z"

    year = spn.year("2008")
    assert year.start_iso == "2008-01-01T00:00:00Z"
    assert year.stop_iso == "2009-01-01T00:00:00Z"


def test_kaguya_esa1_energy_flux_endpoint_exposes_schema_info_and_plan(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.period("2008-02-01", "2008-02-02")

    endpoint = kg.esa1.energy_flux

    assert kg.esa1.eflux is endpoint
    assert "KAGUYA.ESA1.energy_flux" in str(endpoint.info())
    assert endpoint.schema().name == "energy_flux"

    plan = endpoint.plan(time)

    assert plan.dataset_id == "kaguya.esa1.energy_flux"
    assert plan.time == time
    assert [f.provider_path for f in plan.files if f.role == "data"] == [
        "sln-l-pace-3-pbf1-v3.0/20080201/data/IPACE_PBF1_080201_ESA1_V003.dat.gz"
    ]


def test_kaguya_esa1_energy_schema_describes_calibrated_energy_centers(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    schema = kg.esa1.energy.schema()

    assert schema.units == "channel"
    assert "channel index" in schema.description
    assert "PACE INFO energy centers in eV" in schema.description


def test_kaguya_spectrogram_endpoint_preserves_log_color_option(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.period("2008-02-01", "2008-02-02")

    item = kg.esa1.counts.spectrogram(time, y="energy", log_color=True)

    assert item.log_color is True


def test_kaguya_mission_and_esa1_instrument_are_discoverable(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.period("2008-02-01", "2008-02-02")

    assert "KAGUYA" in str(kg.info())
    assert "esa1" in str(kg.info())

    assert kg.esa1.schema().instrument == "esa1"
    assert kg.esa1.plan(time).dataset_id == "kaguya.esa1"
    assert "energy_flux" in str(kg.esa1.info())


def test_kaguya_pace_ion_instruments_expose_esa_style_spectrum_api(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")
    instruments = {
        "ESA2": kg.esa2,
        "IMA": kg.ima,
        "IEA": kg.iea,
    }

    for sensor, instrument in instruments.items():
        sensor_key = sensor.lower()
        data = instrument.load(time)

        assert instrument.schema().instrument == sensor_key
        assert instrument.counts.schema().dims == ("time", "energy", "look")
        assert instrument.energy_flux.schema().dims == ("time", "energy", "look")
        assert instrument.energy.schema().dims == ("energy",)
        assert instrument.quality.schema().dims == ("time",)
        assert instrument.plan(time).dataset_id == f"kaguya.{sensor_key}"
        assert instrument.counts.plan(time).dataset_id == f"kaguya.{sensor_key}.counts"
        assert [
            f.provider_path for f in instrument.counts.plan(time).files if f.role == "data"
        ] == [(f"sln-l-pace-3-pbf1-v3.0/20080201/data/IPACE_PBF1_080201_{sensor}_V003.dat.gz")]
        assert data.instrument == sensor
        assert data.counts.name == "counts"
        assert data.energy_flux.name == "energy_flux"
        assert data.eflux is data.energy_flux
        assert data.to_xarray().attrs["instrument"] == sensor


def test_top_level_load_dispatches_kaguya_pace_spectrum_ids(tmp_path) -> None:
    store = Store(tmp_path / "store")
    time = spn.period("2008-02-01", "2008-02-02")

    for sensor in ("esa2", "ima", "iea"):
        data = spn.load(f"kaguya.{sensor}", time, store=store, download="never")
        counts = spn.load(f"kaguya.{sensor}.counts", time, store=store, download="never")

        assert data.instrument == sensor.upper()
        assert counts.name == "counts"
        assert counts.schema.description == f"Raw {sensor.upper()} counts."


def test_kaguya_guides_return_markdown_pages(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    mission_guide = kg.guide()
    esa1_guide = kg.esa1.guide()
    ima_guide = kg.ima.guide()
    energy_flux_guide = kg.esa1.energy_flux.guide()

    assert mission_guide.language == "ja"
    assert "KAGUYA/SELENE" in str(mission_guide)
    assert "KAGUYA/SELENE は SOPRAN" in str(mission_guide)
    assert "PACE ESA1" in str(esa1_guide)
    assert "energy_flux" in energy_flux_guide.to_markdown()
    assert "| name | dims | units | dtype | frame | time | quality | aliases | description |" in (
        esa1_guide.to_markdown()
    )
    assert "| energy_flux | time, energy, look |" in esa1_guide.to_markdown()
    assert "eflux, differential_energy_flux" in esa1_guide.to_markdown()
    assert "q, quality_flag" in esa1_guide.to_markdown()
    assert kg.guide("esa1") == esa1_guide
    assert kg.guide("ima") == ima_guide
    assert kg.help() == mission_guide
    assert kg.help("esa1") == esa1_guide
    assert kg.help("ima") == ima_guide
    assert kg.esa1.help() == esa1_guide
    assert kg.esa1.energy_flux.help() == energy_flux_guide
    assert energy_flux_guide.source == "sopran.missions.kaguya/ESA1.ja.md"
    assert mission_guide.url == "https://nkzono99.github.io/sopran/data/kaguya/"
    assert esa1_guide.url == "https://nkzono99.github.io/sopran/data/kaguya/pace/"
    assert energy_flux_guide.url == esa1_guide.url
    assert "# KAGUYA/SELENE" in mission_guide._repr_markdown_()


def test_kaguya_guides_can_switch_language(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    mission_ja = kg.guide(language="ja")
    mission_en = kg.guide(language="en")
    esa1_ja = kg.esa1.guide(language="ja")
    energy_flux_ja = kg.esa1.energy_flux.guide(language="ja")

    assert mission_ja.language == "ja"
    assert mission_en.language == "en"
    assert mission_ja.available_languages == ("ja", "en")
    assert mission_ja.language_switcher() == "Lang: 日本語/English"
    assert mission_ja.source == "sopran.missions.kaguya/README.ja.md"
    assert mission_ja.with_language("en").source == "sopran.missions.kaguya/README.md"
    assert mission_ja.with_language("en").url == (
        "https://nkzono99.github.io/sopran/en/data/kaguya/"
    )
    assert esa1_ja.with_language("en").url == (
        "https://nkzono99.github.io/sopran/en/data/kaguya/pace/"
    )
    assert "KAGUYA/SELENE は SOPRAN" in mission_ja.to_markdown()
    assert "vertical slice" in mission_en.to_markdown()
    assert "PACE ESA1 は" in esa1_ja.to_markdown()
    assert "| name | dims | units | dtype | frame | time | quality | aliases | description |" in (
        esa1_ja.to_markdown()
    )
    assert "energy_flux" in energy_flux_ja.to_markdown()
    assert "vertical slice" in mission_ja.to_markdown(language="en")
    assert kg.help(language="ja") == mission_ja
    assert kg.guide("esa1", language="ja") == esa1_ja
    assert kg.help("esa1", language="ja") == esa1_ja
    assert kg.esa1.help(language="ja") == esa1_ja
    assert kg.esa1.energy_flux.help(language="ja") == energy_flux_ja
    with pytest.raises(ValueError, match="language"):
        kg.guide(language="fr")


def test_kaguya_examples_return_markdown_pages(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    mission_example = kg.example().to_markdown()
    instrument_example = kg.esa1.example().to_markdown()
    variable_example = kg.esa1.counts.example().to_markdown()

    assert "kg = spn.Kaguya" in mission_example
    assert "kg.esa1.counts.load(time)" in instrument_example
    assert "kg.esa1.counts.load(time)" in variable_example
    assert "spn.stack" in variable_example


def test_kaguya_esa1_load_returns_typed_data_object_without_downloading(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    esa1 = kg.esa1.load(time)

    assert esa1.instrument == "ESA1"
    assert esa1.time == time
    assert esa1.energy_flux.name == "energy_flux"
    assert esa1.eflux is esa1.energy_flux
    with pytest.raises(ValueError, match="energy_flux requires PACE INFO calibration"):
        kg.esa1.energy_flux.load(time)


def test_kaguya_esa1_load_missing_error_rejects_silent_empty_dataset(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    with pytest.raises(DatasetNotFoundError, match="download='never'"):
        kg.esa1.load(time, missing="error")

    with pytest.raises(DatasetNotFoundError, match="IPACE_PBF1_080201_ESA1_V003.dat.gz"):
        kg.esa1.counts.load(time, missing="error")


def test_kaguya_esa1_load_missing_warn_records_missing_reason(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    with pytest.warns(UserWarning, match="download='never'"):
        data = kg.esa1.load(time, missing="warn")

    assert "download='never'" in data.missing_reason
    assert "missing_reason:" in str(data.info())
    assert data.to_xarray().attrs["missing_reason"] == data.missing_reason


def test_kaguya_esa1_loaded_data_info_returns_info_page(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    info = kg.esa1.load(time).info()

    assert isinstance(info, spn.InfoPage)
    assert info.title == "KAGUYA.ESA1"
    assert "time: 2008-02-01T00:00:00Z to 2008-02-02T00:00:00Z" in str(info)
    assert "variables: energy_flux, counts, energy, quality" in str(info)
    assert "files: 0" in str(info)


def test_kaguya_uses_mission_default_download_policy(tmp_path, monkeypatch) -> None:
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return DownloadResponse(b"downloaded")

    monkeypatch.setattr(kaguya_files, "urlopen", fetch)
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="missing")
    time = spn.day("2008-01-01")
    data = kg.esa1.load(time, calibration=None)
    assert calls == [kg.archive.pds3.url(kg.esa1.provider_paths(time)[0])]
    assert data.files == (kg.archive.pds3.path(kg.esa1.provider_paths(time)[0]),)


def test_kaguya_file_source_wraps_http_errors_and_skips_optional_404(tmp_path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    requested: list[str] = []
    line = (
        b"2008-01-01T00:00:00,  -155.0,  -305.2, -1791.2,  -2.61,   2.98,  -1.09,  "
        b"157120.9, -356486.3,  -14589.0,  -1.26,  -3.78,  -1.00\n"
    )

    def fake_urlopen(url, *, timeout):
        requested.append(url)
        if "/optional/" in url:
            raise kaguya_files.HTTPError(url, 404, "Not Found", None, None)
        return DownloadResponse(line)

    monkeypatch.setattr(kaguya_files, "urlopen", fake_urlopen)
    kg = spn.Kaguya(store=store, download="missing")

    data = kg.lmag.load(spn.day("2008-01-01"))

    assert len(data.files) == 1
    assert len(requested) == 1 and "/nominal/" in requested[0]
    record = store.raw_file(data.files[0])
    assert record.manifest()["download_url"].endswith("MAG_TS20080101.dat")
    assert record.verify_checksum()
    assert list(store.raw_path().rglob(f"*{TEMP_MARKER}*")) == []

    def server_error(url, *, timeout):
        raise kaguya_files.HTTPError(url, 500, "Server Error", None, None)

    monkeypatch.setattr(kaguya_files, "urlopen", server_error)
    with pytest.raises(DownloadError, match="HTTP 500") as error:
        kg.lmag.load(spn.day("2008-01-02"))
    assert isinstance(error.value.__cause__, kaguya_files.HTTPError)


def test_kaguya_download_registers_raw_file_manifest(tmp_path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"

    def fake_urlopen(url, *, timeout):
        return DownloadResponse(b"downloaded")

    monkeypatch.setattr(kaguya_files, "urlopen", fake_urlopen)
    kg = spn.Kaguya(store=store, download="missing")

    data = kg.esa1.load(spn.day("2008-01-01"))

    assert data.files == (store.raw_path("kaguya", "darts-pds3") / remote_file,)
    record = store.raw_file(Path("kaguya") / "darts-pds3" / remote_file)
    manifest = record.manifest()
    assert manifest["mission"] == "kaguya"
    assert manifest["provider"] == "darts-pds3"
    assert manifest["provider_path"] == remote_file
    assert manifest["version"] == "v3.0"
    assert manifest["download_url"] == kg.archive.pds3.url(remote_file)
    assert manifest["size_bytes"] == len(b"downloaded")
    assert record.verify_checksum()


def test_kaguya_file_source_download_removes_partial_file_on_failure(
    tmp_path,
    monkeypatch,
) -> None:
    source = spn.Kaguya(store=Store(tmp_path)).archive.pds3
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    target = source.path(remote_file)

    def fake_urlopen(url, *, timeout):
        return DownloadResponse(b"partial", fail=True)

    monkeypatch.setattr(kaguya_files, "urlopen", fake_urlopen)

    with pytest.raises(DownloadError, match="network interrupted"):
        source.fetch(remote_file, download="missing")

    assert not target.exists()
    assert list(target.parent.glob(f"*{TEMP_MARKER}*")) == []


def test_kaguya_file_source_overwrite_failure_preserves_existing_file(
    tmp_path,
    monkeypatch,
) -> None:
    source = spn.Kaguya(store=Store(tmp_path)).archive.pds3
    remote_file = "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    target = source.path(remote_file)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"existing")

    def fake_urlopen(url, *, timeout):
        return DownloadResponse(b"partial", fail=True)

    monkeypatch.setattr(kaguya_files, "urlopen", fake_urlopen)

    with pytest.raises(DownloadError, match="network interrupted"):
        source.fetch(remote_file, download="always")

    assert target.read_bytes() == b"existing"
    assert list(target.parent.glob(f"*{TEMP_MARKER}*")) == []


def test_kaguya_file_source_rejects_truncated_download(tmp_path, monkeypatch):
    response = DownloadResponse(b"truncated")
    response.headers["Content-Length"] = "100"
    monkeypatch.setattr(kaguya_files, "urlopen", lambda *a, **k: response)
    source = spn.Kaguya(store=Store(tmp_path)).archive.pds3
    with pytest.raises(DownloadError) as error:
        source.fetch("data", download="missing")
    assert "Incomplete" in str(error.value)
    assert list(source.path("data").parent.iterdir()) == []


@pytest.mark.parametrize("during_body", [False, True])
def test_kaguya_file_source_times_out_on_stalled_server(tmp_path, during_body):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Event, Thread

    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if during_body:
                self.send_response(200)
                self.send_header("Content-Length", "10")
                self.end_headers()
                self.wfile.write(b"a")
                self.wfile.flush()
            release.wait(2)

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        source = kaguya_files.ArchiveFiles(
            Store(tmp_path), "kaguya", "test", f"http://127.0.0.1:{server.server_port}/", 0.1
        )
        try:
            with pytest.raises(DownloadError) as error:
                source.fetch("data", download="missing")
            assert isinstance(error.value.__cause__, TimeoutError | kaguya_files.URLError)
            assert list(source.path("data").parent.iterdir()) == []
        finally:
            release.set()
            server.shutdown()
            worker.join()


def test_kaguya_reads_default_download_policy_from_environment(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SOPRAN_DOWNLOAD_MODE", "missing")

    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    assert kg.download == "missing"

    monkeypatch.setenv("SOPRAN_OFFLINE", "1")

    offline = spn.Kaguya(store=Store(tmp_path / "store"))

    assert offline.download == "never"


def test_kaguya_and_omni_follow_session_and_user_download_defaults(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("SOPRAN_DOWNLOAD_MODE", raising=False)
    monkeypatch.delenv("SOPRAN_OFFLINE", raising=False)
    config = tmp_path / "config.toml"
    config.write_text('[defaults]\ndownload = "always"\n', encoding="utf-8")
    monkeypatch.setenv("SOPRAN_CONFIG", str(config))
    store = Store(tmp_path / "store")

    assert spn.Kaguya(store=store).download == "always"
    with spn.config.using(download="never"):
        assert spn.Kaguya(store=store).download == "never"
        assert spn.Omni(store=store).download == "never"
        assert spn.Kaguya(store=store, download="missing").download == "missing"
    monkeypatch.setenv("SOPRAN_OFFLINE", "1")
    assert spn.Kaguya(store=store).download == "never"


def test_kaguya_esa1_exposes_core_variable_endpoints(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    assert kg.esa1.counts.schema().dims == ("time", "energy", "look")
    assert kg.esa1.energy.schema().dims == ("energy",)
    assert kg.esa1.quality.schema().dims == ("time",)
    assert kg.esa1.counts.load(time).name == "counts"


def test_kaguya_endpoint_discovery_does_not_touch_source_io(tmp_path, monkeypatch) -> None:
    def refuse(*args, **kwargs):
        pytest.fail("discovery performed retrieval")

    monkeypatch.setattr(kaguya_files.ArchiveFiles, "resolve", refuse)
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.day("2008-01-01")

    endpoints = [
        kg.esa1.counts,
        kg.ima.counts,
        kg.lmag.magnetic_field,
        kg.lrs.npw_rx1,
    ]

    assert [endpoint.name for endpoint in endpoints] == [
        "counts",
        "counts",
        "magnetic_field",
        "npw_rx1",
    ]
    assert [endpoint.schema().name for endpoint in endpoints] == [
        "counts",
        "counts",
        "magnetic_field",
        "npw_rx1",
    ]
    assert [f.provider_path for f in kg.esa1.counts.plan(time).files if f.role == "data"] == [
        "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_ESA1_V003.dat.gz"
    ]
    assert [f.provider_path for f in kg.ima.counts.plan(time).files if f.role == "data"] == [
        "sln-l-pace-3-pbf1-v3.0/20080101/data/IPACE_PBF1_080101_IMA_V003.dat.gz"
    ]
    assert "KAGUYA.ESA1.counts" in str(kg.esa1.counts.info())
    assert "KAGUYA.IMA.counts" in str(kg.ima.counts.info())


def test_kaguya_esa1_to_xarray_returns_schema_backed_empty_dataset(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    time = spn.period("2008-02-01", "2008-02-02")

    ds = kg.esa1.load(time).to_xarray()

    assert ds.attrs["mission"] == "kaguya"
    assert ds.attrs["instrument"] == "ESA1"
    assert set(ds.data_vars) == {"energy_flux", "counts", "quality"}
    assert "energy" in ds.coords
    assert ds["energy"].attrs["description"].startswith("PACE ESA1 energy channel index")
    assert ds["energy"].attrs["units"] == "channel"
    assert ds["quality"].attrs["units"] == "flag"
    assert ds["energy_flux"].attrs["physical_validity"] == "placeholder"
    assert ds["energy_flux"].attrs["calibration_status"] == "not_loaded"


def test_kaguya_esa1_counts_reduce_look_handles_mixed_record_shapes() -> None:
    first_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    second_time = datetime(2008, 8, 2, 0, 1, tzinfo=UTC).timestamp()
    first = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    second = PaceRecord(
        type=0x00,
        index=1,
        arrays={"cnt": np.full((32, 16, 64), 2, dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=(
            {"time": first_time, "data_quality": 0},
            {"time": second_time, "data_quality": 0},
        ),
        records={0x01: (first,), 0x00: (second,)},
        source_files=(),
        record_order=(first, second),
    )
    data = KaguyaESA1Data(time=spn.day("2008-08-02"))
    object.__setattr__(data, "pace", pace)

    frame = data.to_polars("counts", reduce_look="sum")

    assert frame.shape == (64, 3)
    rows = frame.filter(pl.col("energy") == 0).sort("time").to_dicts()
    assert rows[0]["counts"] == 64
    assert rows[1]["counts"] == 2048


def test_kaguya_esa1_counts_masks_pace_fill_value() -> None:
    sample_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    counts = np.ones((32, 4, 16), dtype=np.uint16)
    counts[0, :, :] = 65535
    record = PaceRecord(type=0x01, index=0, arrays={"cnt": counts})
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "data_quality": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    data = KaguyaESA1Data(time=spn.day("2008-08-02"))
    object.__setattr__(data, "pace", pace)

    dataset = data.to_xarray()
    frame = data.to_polars("counts", reduce_look="sum")

    assert np.isnan(dataset["counts"].values[0, 0, 0])
    assert np.isnan(frame.filter(pl.col("energy") == 0)["counts"][0])
    assert frame.filter(pl.col("energy") == 1)["counts"][0] == 64


def test_kaguya_esa1_to_xarray_pads_mixed_look_record_shapes() -> None:
    first_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    second_time = datetime(2008, 8, 2, 0, 1, tzinfo=UTC).timestamp()
    first = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    second = PaceRecord(
        type=0x00,
        index=1,
        arrays={"cnt": np.full((32, 16, 64), 2, dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=(
            {"time": first_time, "data_quality": 0},
            {"time": second_time, "data_quality": 0},
        ),
        records={0x01: (first,), 0x00: (second,)},
        source_files=(),
        record_order=(first, second),
    )
    data = KaguyaESA1Data(time=spn.day("2008-08-02"))
    object.__setattr__(data, "pace", pace)

    dataset = data.to_xarray()

    assert dataset["counts"].shape == (2, 32, 1024)
    assert dataset["counts"].values[0, 0, 0] == 1
    assert np.isnan(dataset["counts"].values[0, 0, 64])
    assert dataset["counts"].values[1, 0, 1023] == 2


def test_kaguya_esa1_to_polars_uses_array_layout_for_unreduced_counts() -> None:
    sample_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "data_quality": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    data = KaguyaESA1Data(time=spn.day("2008-08-02"))
    object.__setattr__(data, "pace", pace)

    frame = data.to_polars("counts")

    assert frame.shape == (1, 2)
    assert frame.columns == ["time", "counts"]
    assert frame.schema["counts"] == pl.Array(pl.Float64, shape=(32, 64))


def test_kaguya_esa1_to_polars_rejects_large_long_table_when_requested() -> None:
    sample_time = datetime(2008, 8, 2, 0, 0, tzinfo=UTC).timestamp()
    record = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": np.ones((32, 4, 16), dtype=np.uint16)},
    )
    pace = PaceData(
        sensor=0,
        headers=({"time": sample_time, "data_quality": 0},),
        records={0x01: (record,)},
        source_files=(),
        record_order=(record,),
    )
    data = KaguyaESA1Data(time=spn.day("2008-08-02"))
    object.__setattr__(data, "pace", pace)

    with pytest.raises(ValueError, match="would create 2048 rows"):
        data.to_polars("counts", layout="long", max_rows=100)

    frame = data.to_polars("counts", layout="long", max_rows=100, allow_large=True)

    assert frame.shape == (2048, 4)


def test_kaguya_esa1_variable_typo_suggests_available_endpoint(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(AttributeError) as exc:
        _ = kg.esa1.flux

    message = str(exc.value)
    assert "Kaguya.ESA1 has no variable 'flux'" in message
    assert "energy_flux" in message
    assert "kg.esa1.info()" in message


def test_kaguya_esa1_variable_typo_uses_schema_aliases_for_suggestion(
    tmp_path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(AttributeError) as exc:
        _ = kg.esa1.qualty

    message = str(exc.value)
    assert "Kaguya.ESA1 has no variable 'qualty'" in message
    assert "Available variables:" in message
    assert "quality" in message
    assert "Did you mean:\n  quality?" in message
    assert "kg.esa1.quality.load(time)" in message


def test_kaguya_esa1_variable_alias_typo_suggests_canonical_variable(
    tmp_path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(AttributeError) as exc:
        _ = kg.esa1.quality_flag

    message = str(exc.value)
    assert "Kaguya.ESA1 has no variable 'quality_flag'" in message
    assert "Did you mean:\n  quality?" in message
    assert "kg.esa1.quality.load(time)" in message


def test_kaguya_esa1_load_without_time_explains_required_period(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(ValueError) as exc:
        kg.esa1.energy_flux.load()

    message = str(exc.value)
    assert "Time range is required for Kaguya.ESA1.energy_flux" in message
    assert 'time = spn.period("2008-02-01", "2008-02-02")' in message


def test_kaguya_esa1_variable_load_without_time_uses_endpoint_examples(
    tmp_path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(ValueError) as exc:
        kg.esa1.quality.load()

    message = str(exc.value)
    assert "Time range is required for Kaguya.ESA1.quality" in message
    assert "kg.esa1.quality.load(time)" in message
    assert "case.kaguya.esa1.quality.load()" in message
    assert "kg.esa1.energy_flux.load(time)" not in message


def test_kaguya_endpoint_coverage_summarizes_missing_data_by_day_and_caches(
    tmp_path,
) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store, download="never")
    time = spn.period("2008-02-01", "2008-02-03")

    coverage = kg.esa1.counts.coverage(time, freq="day", cache="use")

    assert coverage.select(
        "bin_start",
        "bin_stop",
        "freq",
        "source_dataset",
        "sample_count",
        "finite_sample_count",
        "sample_time_count",
        "expected_remote_files",
        "available_source_files",
    ).to_dicts() == [
        {
            "bin_start": "2008-02-01T00:00:00Z",
            "bin_stop": "2008-02-02T00:00:00Z",
            "freq": "day",
            "source_dataset": "kaguya.esa1.counts",
            "sample_count": 0,
            "finite_sample_count": 0,
            "sample_time_count": 0,
            "expected_remote_files": 1,
            "available_source_files": 0,
        },
        {
            "bin_start": "2008-02-02T00:00:00Z",
            "bin_stop": "2008-02-03T00:00:00Z",
            "freq": "day",
            "source_dataset": "kaguya.esa1.counts",
            "sample_count": 0,
            "finite_sample_count": 0,
            "sample_time_count": 0,
            "expected_remote_files": 1,
            "available_source_files": 0,
        },
    ]

    cached = store.dataset(
        "kaguya.esa1.counts.coverage",
        layer="features",
        variant_id=coverage_variant_id(
            "day",
            {
                "source_dataset": "kaguya.esa1.counts",
                "metric": "finite_sample_count",
                "product_version": "003",
            },
        ),
    )

    assert cached.manifest()["variant"]["product_version"] == "003"
    assert cached.manifest()["parameters"]["coverage"] == {
        "freq": "day",
        "source_dataset": "kaguya.esa1.counts",
        "metric": "finite_sample_count",
    }


def test_kaguya_endpoint_coverage_counts_finite_samples_from_loaded_counts(
    tmp_path,
    monkeypatch,
) -> None:
    first_time = datetime(2008, 2, 1, 0, 0, tzinfo=UTC).timestamp()
    second_time = datetime(2008, 2, 2, 0, 0, tzinfo=UTC).timestamp()
    first_counts = np.ones((32, 4, 16), dtype=np.uint16)
    second_counts = np.ones((32, 4, 16), dtype=np.uint16)
    second_counts[0, :, :] = 65535
    first = PaceRecord(
        type=0x01,
        index=0,
        arrays={"cnt": first_counts},
    )
    second = PaceRecord(
        type=0x01,
        index=1,
        arrays={"cnt": second_counts},
    )
    pace = PaceData(
        sensor=0,
        headers=(
            {"time": first_time, "data_quality": 0},
            {"time": second_time, "data_quality": 0},
        ),
        records={0x01: (first, second)},
        source_files=(),
        record_order=(first, second),
    )
    time = spn.period("2008-02-01", "2008-02-03")
    data = KaguyaESA1Data(time=time)
    object.__setattr__(data, "pace", pace)
    kg = spn.Kaguya(store=Store(tmp_path / "store"), download="never")
    monkeypatch.setattr(kg.esa1, "load", lambda *args, **kwargs: data)

    coverage = kg.esa1.counts.coverage(time, freq="day", cache="never")

    assert coverage.select(
        "bin_start",
        "sample_count",
        "finite_sample_count",
        "sample_time_count",
        "valid_fraction",
    ).to_dicts() == [
        {
            "bin_start": "2008-02-01T00:00:00Z",
            "sample_count": 2048,
            "finite_sample_count": 2048,
            "sample_time_count": 1,
            "valid_fraction": 1.0,
        },
        {
            "bin_start": "2008-02-02T00:00:00Z",
            "sample_count": 2048,
            "finite_sample_count": 1984,
            "sample_time_count": 1,
            "valid_fraction": 0.96875,
        },
    ]


def test_kaguya_esa1_instrument_load_without_time_uses_instrument_examples(
    tmp_path,
) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))

    with pytest.raises(ValueError) as exc:
        kg.esa1.load()

    message = str(exc.value)
    assert "Time range is required for Kaguya.ESA1" in message
    assert "kg.esa1.load(time)" in message
    assert "case.kaguya.esa1.load()" in message
    assert "kg.esa1.energy_flux.load(time)" not in message


def test_kaguya_esa1_pipeline_records_lazy_stage_plan(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.month("2008-02")

    pipe = (
        kg.esa1.pipeline(time)
        .download()
        .decode()
        .normalize()
        .select_variables("energy_flux", "counts", "quality")
        .quicklook(
            "esa1_counts",
            frame="SSE",
            aggregation={"mode": "native", "note": "pipeline-plan"},
        )
        .write("kaguya.esa1.normalized", layer="normalized")
    )

    plan = pipe.plan()

    assert plan.source == "kaguya.esa1"
    assert plan.time == time
    assert plan.stage_names == (
        "download",
        "decode",
        "normalize",
        "select_variables",
        "quicklook",
        "write",
    )
    assert plan.output_dataset == "kaguya.esa1.normalized"
    assert plan.output_layer == "normalized"
    quicklook_stage = plan.stages[4]
    assert quicklook_stage.parameters["frame"] == "SSE"
    assert quicklook_stage.parameters["aggregation"] == {
        "mode": "native",
        "note": "pipeline-plan",
    }


def test_pipeline_write_accepts_database_product_reference(tmp_path) -> None:
    store = Store(tmp_path / "store")
    kg = spn.Kaguya(store=store)
    product = store.database("wake_events").product("raw_counts")

    pipe = kg.esa1.pipeline(spn.month("2008-02")).decode().select_variables("counts").write(product)

    plan = pipe.plan()

    assert product.dataset_id == "wake_events.raw_counts"
    assert product.layer == "databases"
    assert plan.output_dataset == "wake_events.raw_counts"
    assert plan.output_layer == "databases"


def test_pipeline_scan_reads_stored_normalized_variable(tmp_path) -> None:
    store = Store(tmp_path / "store")
    time = spn.day("2008-01-01")
    frame = pl.DataFrame(
        {
            "time": ["2008-01-01T00:00:08Z", "2008-01-02T00:00:08Z"],
            "energy": [0, 0],
            "counts": [64, 128],
        }
    )
    store.write_parquet_dataset(
        dataset_id="kaguya.esa1.counts",
        layer="normalized",
        mission="kaguya",
        instrument="esa1",
        product="counts",
        schema=KAGUYA_ESA1_SCHEMA,
        time_coverage=time,
        frame=frame,
    )
    kg = spn.Kaguya(store=store)

    lazy = kg.esa1.pipeline(time).from_normalized().select_variables("counts").scan()

    assert lazy.collect().to_dicts() == [
        {"time": "2008-01-01T00:00:08Z", "energy": 0, "counts": 64}
    ]


def test_endpoint_pipeline_scan_reads_default_normalized_variable(tmp_path) -> None:
    store = Store(tmp_path / "store")
    time = spn.day("2008-01-01")
    frame = pl.DataFrame(
        {
            "time": ["2008-01-01T00:00:08Z", "2008-01-02T00:00:08Z"],
            "energy": [0, 0],
            "counts": [64, 128],
        }
    )
    store.write_parquet_dataset(
        dataset_id="kaguya.esa1.counts",
        layer="normalized",
        mission="kaguya",
        instrument="esa1",
        product="counts",
        schema=KAGUYA_ESA1_SCHEMA,
        time_coverage=time,
        frame=frame,
    )
    kg = spn.Kaguya(store=store)

    lazy = kg.esa1.counts.pipeline(time).from_normalized().scan()

    assert lazy.collect().to_dicts() == [
        {"time": "2008-01-01T00:00:08Z", "energy": 0, "counts": 64}
    ]


def test_pipeline_scan_filters_datetime_time_column(tmp_path) -> None:
    store = Store(tmp_path / "store")
    time = spn.day("2008-01-01")
    frame = pl.DataFrame(
        {
            "time": [
                datetime(2008, 1, 1, 0, 0, 8),
                datetime(2008, 1, 2, 0, 0, 8),
            ],
            "energy": [0, 0],
            "counts": [64, 128],
        }
    )
    store.write_parquet_dataset(
        dataset_id="kaguya.esa1.counts",
        layer="normalized",
        mission="kaguya",
        instrument="esa1",
        product="counts",
        schema=KAGUYA_ESA1_SCHEMA,
        time_coverage=time,
        frame=frame,
    )
    kg = spn.Kaguya(store=store)

    rows = (
        kg.esa1.pipeline(time)
        .from_normalized()
        .select_variables("counts")
        .scan()
        .collect()
        .to_dicts()
    )

    assert len(rows) == 1
    assert rows[0]["counts"] == 64


def test_pipeline_collect_materializes_stored_normalized_data(tmp_path) -> None:
    store = Store(tmp_path / "store")
    time = spn.day("2008-01-01")
    frame = pl.DataFrame({"time": ["2008-01-01T00:00:08Z"], "energy": [0], "counts": [64]})
    store.write_parquet_dataset(
        dataset_id="kaguya.esa1.counts",
        layer="normalized",
        mission="kaguya",
        instrument="esa1",
        product="counts",
        schema=KAGUYA_ESA1_SCHEMA,
        time_coverage=time,
        frame=frame,
    )
    kg = spn.Kaguya(store=store)

    collected = kg.esa1.pipeline(time).from_normalized().select_variables("counts").collect()

    assert collected.to_dicts() == frame.to_dicts()


def test_pipeline_dry_run_returns_result_without_executing(tmp_path) -> None:
    kg = spn.Kaguya(store=Store(tmp_path / "store"))
    time = spn.month("2008-02")
    pipe = (
        kg.esa1.pipeline(time)
        .download()
        .decode()
        .select_variables("counts")
        .write(
            "kaguya.esa1.counts",
            layer="normalized",
        )
    )

    result = pipe.run(dry_run=True, download="always")

    assert result.status == "planned"
    assert result.run_parameters == {
        "download": "always",
        "dry_run": True,
        "mode": "create",
        "on_error": "fail",
        "only_failed": False,
        "resume": False,
    }
    assert result.plan.stage_names == ("download", "decode", "select_variables", "write")
    assert result.plan.output_dataset == "kaguya.esa1.counts"
    assert result.plan.to_dict() == {
        "source": "kaguya.esa1",
        "start": "2008-02-01T00:00:00Z",
        "stop": "2008-03-01T00:00:00Z",
        "output_dataset": "kaguya.esa1.counts",
        "output_layer": "normalized",
        "stages": [
            {"name": "download", "parameters": {}},
            {"name": "decode", "parameters": {}},
            {"name": "select_variables", "parameters": {"names": ["counts"]}},
            {
                "name": "write",
                "parameters": {"dataset": "kaguya.esa1.counts", "layer": "normalized"},
            },
        ],
    }
    assert result.to_dict()["run_parameters"] == result.run_parameters
    text = str(result)
    assert "SOPRAN pipeline result" in text
    assert "status: planned" in text
    assert "run: dry_run=True mode='create' download='always'" in text
    assert "source: kaguya.esa1" in text
    assert "time: 2008-02-01T00:00:00Z .. 2008-03-01T00:00:00Z" in text
    assert "output: kaguya.esa1.counts (normalized)" in text
    assert "- select_variables names=['counts']" in text


def test_project_case_supplies_time_to_kaguya_endpoints(tmp_path) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "sopran.toml").write_text(
        """
[defaults]
download = "never"

[cases.wake_20080201]
start = "2008-02-01T00:00:00"
stop = "2008-02-02T00:00:00"
""".strip(),
        encoding="utf-8",
    )

    project = spn.Project(project_root, store=Store(tmp_path / "store"))
    case = project.case("wake_20080201")

    esa1 = case.kaguya.esa1.load()
    plan = case.kaguya.esa1.energy_flux.plan()

    assert esa1.time == case.time
    assert plan.time == case.time
    assert [f.provider_path for f in plan.files if f.role == "data"] == [
        "sln-l-pace-3-pbf1-v3.0/20080201/data/IPACE_PBF1_080201_ESA1_V003.dat.gz"
    ]
    with pytest.raises(ValueError, match="energy_flux requires PACE INFO calibration"):
        case.kaguya.esa1.energy_flux.load()
