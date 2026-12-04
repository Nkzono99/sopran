"""Registry of the top-level data sources that a View binds.

Mission and body packages register themselves, so ``core`` never imports them.
``spn.kaguya``, ``view.kaguya``, ``case.kaguya`` and ``spn.load("kaguya...")``
all build their objects through this table. Users register sources that SOPRAN
does not ship in the same way, from their own module or script.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sopran.core.view import View

SourceFactory = Callable[["View"], Any]

_SOURCES: dict[str, str | SourceFactory] = {}


def register_source(name: str, factory: str | SourceFactory) -> None:
    """Register ``factory`` as the source ``name``.

    ``factory`` is a callable taking a :class:`~sopran.core.view.View`, such as
    ``MyMission.from_view``, or the string ``"module:attribute.path"`` of one,
    imported on first use. It must return a source object bound to that view's
    time, region and context. Registering the same factory again does nothing;
    a different factory under a registered name raises ``ValueError``.
    """

    if not name.isidentifier() or name.startswith("_"):
        raise ValueError(f"source name must be a public identifier: {name!r}")
    if isinstance(factory, str):
        module, separator, attribute = factory.partition(":")
        if not module or not separator or not attribute:
            raise ValueError(f"source factory must look like 'module:attribute': {factory!r}")
    elif not callable(factory):
        raise TypeError(
            f"source factory must be a callable or a 'module:attribute' string: {factory!r}"
        )
    existing = _SOURCES.get(name)
    if existing is not None and existing != factory:
        raise ValueError(f"source {name!r} is already registered as {_describe(existing)}")
    _SOURCES[name] = factory


def source_names() -> tuple[str, ...]:
    """Names of the registered sources, in registration order."""

    return tuple(_SOURCES)


def build_source(name: str, view: View) -> Any:
    """Build the registered source ``name`` bound to ``view``."""

    try:
        factory = _SOURCES[name]
    except KeyError:
        available = ", ".join(_SOURCES) or "none"
        raise KeyError(f"Unknown SOPRAN source {name!r}. Available sources: {available}") from None
    if not isinstance(factory, str):
        return factory(view)
    module, _, attribute = factory.partition(":")
    target: Any = import_module(module)
    for part in attribute.split("."):
        target = getattr(target, part)
    return target(view)


def _describe(factory: str | SourceFactory) -> str:
    if isinstance(factory, str):
        return repr(factory)
    qualname = getattr(factory, "__qualname__", type(factory).__qualname__)
    return f"{getattr(factory, '__module__', '?')}:{qualname}"


__all__ = ["SourceFactory", "build_source", "register_source", "source_names"]
