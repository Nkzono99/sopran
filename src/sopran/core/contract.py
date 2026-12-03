"""The exploration contract shared by every data source, instrument and endpoint.

Every level answers ``info()`` (short description), ``guide()`` (documentation),
``example()`` (code to try); instruments and endpoints also answer ``schema()``;
endpoints answer ``plan()`` with a :class:`~sopran.core.plan.LoadPlan` and read
with ``load()``. A source lists its endpoints with ``endpoints()``, keyed by their
dotted path below the source (``"mag.magnetic_field"``), so tools and tests can
walk every product without importing mission modules.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from typing import Any, Protocol, runtime_checkable

from sopran.core.pages import GuidePage, InfoPage
from sopran.core.plan import LoadPlan
from sopran.core.schema import InstrumentSchema, VariableSchema


@runtime_checkable
class Explorable(Protocol):
    def info(self) -> InfoPage: ...

    def guide(self, *, language: str = "ja") -> GuidePage: ...

    def example(self) -> GuidePage: ...


@runtime_checkable
class Instrument(Explorable, Protocol):
    def schema(self) -> InstrumentSchema | VariableSchema: ...


@runtime_checkable
class DataEndpoint(Instrument, Protocol):
    def plan(self, *args: Any, **kwargs: Any) -> LoadPlan: ...

    def load(self, *args: Any, **kwargs: Any) -> object: ...


@runtime_checkable
class DataSource(Explorable, Protocol):
    def endpoints(self) -> Mapping[str, DataEndpoint]: ...


def endpoint_parents(source: object, path: str) -> tuple[tuple[str, object], ...]:
    """Intermediate objects (instruments, probes) between ``source`` and ``path``."""

    parents: list[tuple[str, object]] = []
    current = source
    parts = path.split(".")
    for index, part in enumerate(parts[:-1]):
        current = getattr(current, part)
        parents.append((".".join(parts[: index + 1]), current))
    return tuple(parents)


def contract_problems(
    name: str,
    source: object,
    *,
    call_plan: Callable[[str, DataEndpoint], LoadPlan | None] | None = None,
) -> list[str]:
    """Contract violations of one source, its intermediate levels and endpoints.

    ``call_plan(path, endpoint)`` runs the endpoint's plan in the caller's setting
    (for example a View with a time and a region) and returns the plan, or
    ``None`` to skip it. By default ``plan()`` is called without arguments when
    its signature allows that.
    """

    problems: list[str] = []
    problems.extend(_explorable_problems(name, source))
    endpoints_method = getattr(source, "endpoints", None)
    if not callable(endpoints_method):
        return [*problems, f"{name}: missing endpoints()"]
    endpoints = endpoints_method()
    if not isinstance(endpoints, Mapping) or not endpoints:
        return [*problems, f"{name}: endpoints() must return a non-empty mapping"]
    checked: set[int] = set()
    for path, endpoint in endpoints.items():
        label = f"{name}.{path}"
        try:
            resolved = _resolve(source, path)
        except AttributeError:
            problems.append(f"{label}: endpoints() key is not an attribute path")
            continue
        if resolved is not endpoint:
            problems.append(f"{label}: endpoints() value differs from the attribute")
        for parent_path, parent in endpoint_parents(source, path):
            if id(parent) in checked:
                continue
            checked.add(id(parent))
            parent_label = f"{name}.{parent_path}"
            problems.extend(_explorable_problems(parent_label, parent))
            problems.extend(_schema_problems(parent_label, parent))
        problems.extend(_explorable_problems(label, endpoint))
        problems.extend(_schema_problems(label, endpoint))
        problems.extend(_endpoint_problems(label, path, endpoint, call_plan))
    return problems


def _resolve(source: object, path: str) -> object:
    current = source
    for part in path.split("."):
        current = getattr(current, part)
    return current


def _explorable_problems(label: str, value: object) -> list[str]:
    problems = []
    for method, expected in (("info", InfoPage), ("example", GuidePage)):
        function = getattr(value, method, None)
        if not callable(function):
            problems.append(f"{label}: missing {method}()")
            continue
        result = function()
        if not isinstance(result, expected):
            problems.append(f"{label}.{method}() returned {type(result).__name__}")
    guide = getattr(value, "guide", None)
    if not callable(guide):
        problems.append(f"{label}: missing guide()")
    else:
        for language in ("ja", "en"):
            result = guide(language=language)
            if not isinstance(result, GuidePage):
                problems.append(
                    f"{label}.guide(language={language!r}) returned {type(result).__name__}"
                )
    return problems


def _schema_problems(label: str, value: object) -> list[str]:
    function = getattr(value, "schema", None)
    if not callable(function):
        return [f"{label}: missing schema()"]
    result = function()
    if not isinstance(result, (InstrumentSchema, VariableSchema)):
        return [f"{label}.schema() returned {type(result).__name__}"]
    return []


def _endpoint_problems(
    label: str,
    path: str,
    endpoint: object,
    call_plan: Callable[[str, DataEndpoint], LoadPlan | None] | None,
) -> list[str]:
    problems = []
    for method in ("plan", "load"):
        if not callable(getattr(endpoint, method, None)):
            problems.append(f"{label}: missing {method}()")
    if problems:
        return problems
    plan_method = endpoint.plan  # type: ignore[attr-defined]
    if call_plan is not None:
        plan = call_plan(path, endpoint)  # type: ignore[arg-type]
        if plan is None:  # the caller chose to skip this endpoint
            return problems
    elif _callable_without_arguments(plan_method):
        plan = plan_method()
    else:
        return [f"{label}.plan() needs arguments beyond the view's selection"]
    if not isinstance(plan, LoadPlan):
        problems.append(f"{label}.plan() returned {type(plan).__name__}, not LoadPlan")
    return problems


def _callable_without_arguments(function: Callable[..., Any]) -> bool:
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return False
    return all(
        parameter.default is not inspect.Parameter.empty
        or parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        for parameter in signature.parameters.values()
    )


__all__ = [
    "DataEndpoint",
    "DataSource",
    "Explorable",
    "Instrument",
    "contract_problems",
    "endpoint_parents",
]
