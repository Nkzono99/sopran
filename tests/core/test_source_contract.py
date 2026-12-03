"""Every registered source follows the exploration contract of ``sopran.core.contract``.

Each source answers ``info()``, ``guide()``, ``example()`` and ``endpoints()``;
every level below it answers ``schema()`` as well; every endpoint returns a
:class:`~sopran.core.plan.LoadPlan` from ``plan()`` under a View with a time and a
region, without network access.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import sopran as spn
from sopran.core.contract import DataSource, contract_problems
from sopran.core.plan import LoadPlan
from sopran.core.sources import source_names


def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("plan() and exploration must not access the network")

    for name, module in list(sys.modules.items()):
        if name.startswith("sopran") and hasattr(module, "urlopen"):
            monkeypatch.setattr(module, "urlopen", refuse)
    monkeypatch.setattr("urllib.request.urlopen", refuse)


@pytest.mark.parametrize("name", source_names())
def test_source_follows_the_exploration_contract(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _forbid_network(monkeypatch)
    view = spn.Project(tmp_path, store=spn.Store(tmp_path / "data")).view(
        time=spn.period("2008-08-02T00:00", "2008-08-02T06:00"),
        region=spn.Region(lon=(10.0, 20.0), lat=(-5.0, 5.0)),
        download="never",
    )
    source = view.source(name)

    assert isinstance(source, DataSource)
    plans: dict[str, LoadPlan] = {}

    def call_plan(path: str, endpoint: object) -> LoadPlan:
        plan = endpoint.plan()  # type: ignore[attr-defined]
        plans[path] = plan
        return plan

    problems = contract_problems(name, source, call_plan=call_plan)

    assert problems == []
    for path, plan in plans.items():
        assert plan.dataset_id, f"{name}.{path}: plan has no dataset_id"
        assert all(item.status != "local" for item in plan.files), (
            f"{name}.{path}: an empty Store has no local files"
        )
