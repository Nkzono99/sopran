from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

import pytest

import sopran as spn
from sopran.core import raw_layout
from sopran.core.raw_layout import (
    RawLocation,
    apply_raw_migration,
    canonical_location,
    plan_raw_migration,
    prefix_rule,
    revert_raw_migration,
)
from sopran.store_cli import main as store_main


@pytest.fixture
def isolated_rules(monkeypatch: pytest.MonkeyPatch) -> dict:
    rules: dict = {}
    monkeypatch.setattr(raw_layout, "_RULES", rules)
    return rules


def _write(path: Path, text: str = "data") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_migrate_lunar_prospector_tables_and_reopen_offline(tmp_path):
    store = spn.Store(tmp_path)
    time = spn.day("1998-02-01")
    mag = spn.LunarProspector(store=store, download="never").mag.magnetic_field
    product = mag.plan(time).files[0]
    old = store.raw_path("lunar_prospector", "pds3") / product.provider_path
    _write(old, "1998-02-01T00:00:02.5 32 1 2 3 4 5 6 1 10 11 12 13 14 15 0\n")
    result = apply_raw_migration(plan_raw_migration(store.raw_path()), store_root=tmp_path)
    assert result.journal is not None and mag.plan(time).files[0].status == "local"
    data = mag.load(time, missing="error")
    assert data.to_xarray().values.tolist() == [[4., 5., 6.]]
    assert data.availability.complete
    assert store.raw_file(data.files[0]).verify_checksum()
    assert plan_raw_migration(store.raw_path()).empty
    revert_raw_migration(result.journal)
    assert old.is_file()


def _legacy_store(tmp_path: Path) -> spn.Store:
    store = spn.Store(tmp_path / "store")
    raw = store.raw_path()
    legacy = _write(raw / "artemis" / "themis" / "thb" / "l2" / "fgm" / "2011" / "a_v01.cdf")
    _write(
        legacy.with_name(legacy.name + ".sopran.json"),
        json.dumps(
            {
                "path": "raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf",
                "mission": "artemis",
                "provider": "nasa-spdf",
                "provider_path": "themis/thb/l2/fgm/2011/a_v01.cdf",
                "download_url": "https://spdf.example/themis/thb/l2/fgm/2011/a_v01.cdf",
                "checksum": "sha256:x",
            }
        ),
    )
    _write(raw / "omni" / "omni2_2008.dat", "hourly")
    _write(raw / "notes" / "readme.txt", "kept")
    dataset = store.root / "features" / "artemis" / "fgm" / "dataset.json"
    _write(
        dataset,
        json.dumps(
            {
                "source_files": ["raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf"],
                "variant": {"kernels": [f"{store.root.as_posix()}/raw/omni/omni2_2008.dat"]},
            }
        ),
    )
    return store


def test_migration_moves_files_to_mission_provider_paths_and_rewrites_datasets(
    tmp_path: Path, isolated_rules: dict
) -> None:
    raw_layout.register_raw_layout_rule(
        "omni",
        prefix_rule(
            "omni",
            mission="omni",
            provider="nasa-spdf",
            provider_prefix="low_res_omni/",
            base_url="https://spdf.example/omni/",
        ),
    )
    store = _legacy_store(tmp_path)

    plan = plan_raw_migration(store.raw_path())

    assert {(move.source, move.target) for move in plan.moves} == {
        (
            "artemis/themis/thb/l2/fgm/2011/a_v01.cdf",
            "artemis/nasa-spdf/themis/thb/l2/fgm/2011/a_v01.cdf",
        ),
        ("omni/omni2_2008.dat", "omni/nasa-spdf/low_res_omni/omni2_2008.dat"),
    }
    assert plan.unmanaged == ("notes/readme.txt",)
    assert (store.raw_path("omni", "omni2_2008.dat")).exists()

    result = apply_raw_migration(plan, store_root=store.root)

    moved = store.raw_path(
        "artemis", "nasa-spdf", "themis", "thb", "l2", "fgm", "2011", "a_v01.cdf"
    )
    assert moved.read_text() == "data"
    manifest = json.loads(moved.with_name(moved.name + ".sopran.json").read_text())
    assert manifest["path"] == "raw/artemis/nasa-spdf/themis/thb/l2/fgm/2011/a_v01.cdf"
    assert manifest["checksum"] == "sha256:x"
    assert not store.raw_path("artemis", "themis").exists()
    omni = store.raw_path("omni", "nasa-spdf", "low_res_omni", "omni2_2008.dat")
    omni_manifest = json.loads(omni.with_name(omni.name + ".sopran.json").read_text())
    assert omni_manifest["download_url"] == "https://spdf.example/omni/low_res_omni/omni2_2008.dat"
    assert omni_manifest["checksum"].startswith("sha256:")
    assert omni_manifest["migrated_without_manifest"] is True
    dataset = json.loads((store.root / "features/artemis/fgm/dataset.json").read_text())
    assert dataset["source_files"] == ["raw/artemis/nasa-spdf/themis/thb/l2/fgm/2011/a_v01.cdf"]
    assert dataset["variant"]["kernels"] == [
        f"{store.root.as_posix()}/raw/omni/nasa-spdf/low_res_omni/omni2_2008.dat"
    ]
    assert result.rewritten_manifests == ("features/artemis/fgm/dataset.json",)
    assert plan_raw_migration(store.raw_path()).empty

    assert result.journal is not None
    reverted = revert_raw_migration(result.journal)
    assert (reverted.moved_back, reverted.restored_manifests, reverted.conflicts) == (2, 1, ())
    assert store.raw_path("omni", "omni2_2008.dat").read_text() == "hourly"
    assert not store.raw_path("omni", "omni2_2008.dat.sopran.json").exists()
    restored = json.loads((store.root / "features/artemis/fgm/dataset.json").read_text())
    assert restored["source_files"] == ["raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf"]


def test_migration_reports_conflicts_instead_of_overwriting(
    tmp_path: Path, isolated_rules: dict
) -> None:
    store = _legacy_store(tmp_path)
    existing = store.raw_path(
        "artemis", "nasa-spdf", "themis", "thb", "l2", "fgm", "2011", "a_v01.cdf"
    )
    _write(existing, "newer")

    plan = plan_raw_migration(store.raw_path())

    assert plan.conflicts == (
        "artemis/themis/thb/l2/fgm/2011/a_v01.cdf -> "
        "artemis/nasa-spdf/themis/thb/l2/fgm/2011/a_v01.cdf",
    )
    assert existing.read_text() == "newer"


def test_revert_preserves_a_newer_download_and_its_dataset_references(tmp_path, isolated_rules):
    store = _legacy_store(tmp_path)
    plan = plan_raw_migration(store.raw_path())
    migrated = apply_raw_migration(plan, store_root=store.root)
    target = store.raw_path() / plan.moves[0].target
    target.write_bytes(b"replacement")
    manifest = store.root / "features/artemis/fgm/dataset.json"
    before = manifest.read_bytes()

    result = revert_raw_migration(migrated.journal)

    assert result.conflicts and result.moved_back == 0
    assert manifest.read_bytes() == before and target.read_bytes() == b"replacement"


def test_canonical_location_rejects_paths_that_escape_the_provider(isolated_rules: dict) -> None:
    manifest = {"mission": "x", "provider": "p", "provider_path": "../outside.dat"}

    assert canonical_location(PurePosixPath("x/old/outside.dat"), manifest) is None
    with pytest.raises(ValueError, match="archive-relative"):
        RawLocation("x", "p", "/abs/path")


def test_store_cli_prints_the_plan_without_moving(
    tmp_path: Path, isolated_rules: dict, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _legacy_store(tmp_path)

    assert store_main(["--data-root", str(store.root), "migrate-raw"]) == 0

    printed = json.loads(capsys.readouterr().out)
    assert printed["apply"] is False
    assert len(printed["moves"]) == 1
    assert store.raw_path("artemis", "themis").exists()


def test_migration_never_overwrites_and_revert_resumes_from_the_journal(
    tmp_path: Path, isolated_rules: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _legacy_store(tmp_path)
    plan = plan_raw_migration(store.raw_path())
    target = store.raw_path(*plan.moves[0].target.split("/"))
    _write(target, "arrived after planning")

    journal = tmp_path / "journal.jsonl"
    with pytest.raises(FileExistsError):
        apply_raw_migration(plan, store_root=store.root, journal=journal)

    assert target.read_text() == "arrived after planning"
    reverted = revert_raw_migration(journal)
    assert reverted.moved_back == 0
    assert reverted.conflicts == (f"{plan.moves[0].source} (old path is occupied)",)
    assert store.raw_path(*plan.moves[0].source.split("/")).read_text() == "data"


def test_manifest_rewrite_touches_only_paths_of_this_store(
    tmp_path: Path, isolated_rules: dict
) -> None:
    store = _legacy_store(tmp_path)
    dataset = store.root / "features" / "artemis" / "fgm" / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "source_files": ["raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf"],
                "elsewhere": "https://other.example/raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf",
                "other_store": "/mnt/x/raw/artemis/themis/thb/l2/fgm/2011/a_v01.cdf",
            }
        )
    )

    apply_raw_migration(plan_raw_migration(store.raw_path()), store_root=store.root)

    payload = json.loads(dataset.read_text())
    assert payload["source_files"] == ["raw/artemis/nasa-spdf/themis/thb/l2/fgm/2011/a_v01.cdf"]
    assert payload["elsewhere"].startswith("https://other.example/raw/artemis/themis/")
    assert payload["other_store"].startswith("/mnt/x/raw/artemis/themis/")


def test_locations_reject_drive_letters_and_reserved_characters(isolated_rules: dict) -> None:
    with pytest.raises(ValueError, match="portable path component"):
        RawLocation("C:", "p", "file.dat")
    with pytest.raises(ValueError, match="archive-relative"):
        RawLocation("x", "p", "C:/file.dat")
