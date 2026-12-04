"""Data sources that users add from their own modules (guide/custom-sources.md)."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest

import sopran as spn
from sopran.core import sources
from sopran.core.contract import contract_problems

GUIDES = (Path("docs/ja/guide/custom-sources.md"), Path("docs/en/guide/custom-sources.md"))


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    table = dict(sources._SOURCES)
    monkeypatch.setattr(sources, "_SOURCES", table)
    return table


def _guide_module() -> str:
    blocks = []
    for path in GUIDES:
        text = path.read_text(encoding="utf-8")
        found = re.findall(r"```python\n(# my_mission\.py\n.*?)```", text, flags=re.S)
        assert len(found) == 1, path
        blocks.append(found[0])
    assert blocks[0] == blocks[1], "the Japanese and English guides must show the same module"
    return blocks[0]


def test_guide_example_runs_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: dict[str, object]
) -> None:
    pytest.importorskip("xarray")
    pytest.importorskip("polars")
    pd = pytest.importorskip("pandas")
    np = pytest.importorskip("numpy")
    (tmp_path / "my_mission.py").write_text(_guide_module(), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "my_mission", raising=False)
    my_mission = importlib.import_module("my_mission")
    incoming = tmp_path / "incoming" / "mag_20200101.csv"
    incoming.parent.mkdir()
    times = pd.date_range("2020-01-01", periods=1440, freq="1min")
    pd.DataFrame(
        {"time": times, "bx": np.arange(1440.0), "by": 1.0, "bz": -2.0}
    ).to_csv(incoming, index=False)
    store = spn.Store(tmp_path / "store")
    two_days = spn.period("2020-01-01", "2020-01-03")

    with spn.config.using(store=store.root, download="missing"):
        source = spn.my_mission
        assert contract_problems("my_mission", source) == []
        assert source.mag.magnetic_field.plan(two_days).status_counts() == {"manual": 2}

        stored = source.files.import_file(incoming, my_mission.daily_file("2020-01-01"))
        assert stored == store.raw_path("my_mission", "team", "mag", "2020", "mag_20200101.csv")
        assert source.mag.magnetic_field.plan(two_days).status_counts() == {
            "local": 1,
            "manual": 1,
        }

        field = spn.view(time=two_days).my_mission.mag.magnetic_field.load()
        assert field.to_xarray().shape == (1440, 3)
        assert [unit.reason for unit in field.missing] == ["manual_acquisition"]
        with pytest.raises(spn.DatasetNotFoundError, match="manual"):
            source.mag.magnetic_field.load(two_days, missing="error")

        loaded = spn.load("my_mission.mag.magnetic_field", spn.day("2020-01-01"))
        record = loaded.write_parquet(store, mission="my_mission", instrument="mag")
    assert record.manifest()["source_files"] == ["raw/my_mission/team/mag/2020/mag_20200101.csv"]
    assert store.verify_dataset("my_mission.mag.magnetic_field", layer="normalized")


def test_register_source_accepts_callables(
    tmp_path: Path, registry: dict[str, object]
) -> None:
    built = []

    def factory(view: spn.View) -> str:
        built.append(view.time)
        return "source"

    spn.register_source("user_thing", factory)
    spn.register_source("user_thing", factory)  # the same factory again is fine
    view = spn.Project(tmp_path).view(time=spn.day("2020-01-01"))
    assert view.user_thing == "source"
    assert built == [spn.day("2020-01-01")]
    assert "user_thing" in spn.source_names()

    with pytest.raises(ValueError, match="already registered as .*factory"):
        spn.register_source("user_thing", lambda view: None)
    with pytest.raises(ValueError, match="already registered"):
        spn.register_source("kaguya", factory)
    with pytest.raises(TypeError, match="callable"):
        spn.register_source("other_thing", 3)  # type: ignore[arg-type]


def test_archive_without_base_url_needs_manual_acquisition(tmp_path: Path) -> None:
    store = spn.Store(tmp_path / "store")
    files = spn.ArchiveFiles(store, "user_mission", "team", "")

    planned = files.planned("a/b.dat")
    assert (planned.status, planned.url) == ("manual", None)
    for policy in ("never", "missing", "always"):
        result = files.resolve("a/b.dat", download=policy)
        assert (result.path, result.reason, result.url) == (None, "manual_acquisition", None)
    pattern = re.compile(r"b_v(\d+)\.dat")
    assert files.planned_versioned("a", pattern, "b_v*.dat").status == "manual"
    assert files.resolve_versioned("a", pattern, download="always").reason == "manual_acquisition"

    source = tmp_path / "b.dat"
    source.write_bytes(b"payload")
    files.import_file(source, "a/b.dat")
    files.import_file(source, "a/b_v02.dat")
    assert files.planned("a/b.dat").status == "local"
    for policy in ("never", "missing", "always"):
        assert files.resolve("a/b.dat", download=policy).path == files.path("a/b.dat")
    assert files.resolve_versioned("a", pattern, download="always").path == files.path(
        "a/b_v02.dat"
    )


def test_import_raw_file_copies_and_registers(tmp_path: Path) -> None:
    store = spn.Store(tmp_path / "store")
    source = tmp_path / "outside" / "x.csv"
    source.parent.mkdir()
    source.write_text("a,b\n1,2\n")

    record = store.import_raw_file(
        source, mission="user_mission", provider="team", provider_path="2020/x.csv"
    )
    assert record.path == store.raw_path("user_mission", "team", "2020", "x.csv")
    manifest = record.manifest()
    assert manifest["path"] == "raw/user_mission/team/2020/x.csv"
    assert manifest["provider_path"] == "2020/x.csv"
    assert manifest["download_url"] is None
    assert str(source.parent) not in record.manifest_path.read_text()
    assert record.verify_checksum()
    assert source.read_text() == "a,b\n1,2\n"
    assert not list(record.path.parent.glob("*.sopran-tmp*"))

    again = store.import_raw_file(
        source, mission="user_mission", provider="team", provider_path="2020/x.csv"
    )
    assert again.manifest()["acquired_at"] == manifest["acquired_at"]

    source.write_text("a,b\n3,4\n")
    with pytest.raises(FileExistsError, match="overwrite=True"):
        store.import_raw_file(
            source, mission="user_mission", provider="team", provider_path="2020/x.csv"
        )
    replaced = store.import_raw_file(
        source,
        mission="user_mission",
        provider="team",
        provider_path="2020/x.csv",
        overwrite=True,
    )
    assert replaced.path.read_text() == "a,b\n3,4\n"
    assert replaced.verify_checksum()

    for bad in ("../x.csv", "/abs/x.csv", "c:x.csv", "a\\b.csv", ""):
        with pytest.raises(ValueError):
            store.import_raw_file(
                source, mission="user_mission", provider="team", provider_path=bad
            )
    with pytest.raises(ValueError, match="mission"):
        store.import_raw_file(source, mission="a/b", provider="team", provider_path="x.csv")
    with pytest.raises(FileNotFoundError):
        store.import_raw_file(
            tmp_path / "absent.csv", mission="user_mission", provider="team", provider_path="x"
        )


def test_documented_builds_discovery_pages() -> None:
    class Thing(spn.Documented):
        title = "Thing"
        description = "A thing."
        example_code = "spn.thing.info()"
        docs_url = "https://example.org/thing"

    thing = Thing()
    assert thing.info().title == "Thing"
    for language in ("ja", "en"):
        page = thing.guide(language=language)
        assert page.url == "https://example.org/thing"
        assert "A thing." in page.to_markdown()
    assert "spn.thing.info()" in thing.example().markdown
    with pytest.raises(ValueError):
        thing.guide(language="fr")
