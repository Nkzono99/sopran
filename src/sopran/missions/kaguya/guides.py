"""Guide and example pages of the KAGUYA objects.

Guides are the package Markdown files (``README.md``, ``ESA1.md`` and their ``.ja``
translations) linked to the public documentation pages; examples are short runnable
snippets.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from sopran.core.pages import GuidePage, public_doc_urls

GUIDE_LANGUAGES = ("ja", "en")
# Package guide -> public documentation page.
_PUBLIC_DOC_PATHS = {
    "README.md": "data/kaguya/",
    "ESA1.md": "data/kaguya/pace/",
}
LMAG_DOC_PATH = "data/kaguya/lmag-orbit/"
LRS_DOC_PATH = "data/kaguya/lrs/"
PACE_DOC_PATH = "data/kaguya/pace/"


def read_guide(
    name: str, *, title: str, language: str = "ja", doc_path: str | None = None
) -> GuidePage:
    """Guide page from the package Markdown ``name`` in ``language``.

    ``doc_path`` overrides the public documentation page that the guide links.
    """

    if language not in GUIDE_LANGUAGES:
        raise ValueError(f"KAGUYA guide language is not available: {language}")
    package = files("sopran.missions.kaguya")
    resource_name = _guide_resource_name(name, language)
    resource = package.joinpath(resource_name)
    if not resource.is_file():
        resource_name = name
        resource = package.joinpath(name)
    markdown = resource.read_text(encoding="utf-8")
    translations = {}
    sources = {}
    for available_language in GUIDE_LANGUAGES:
        if available_language == language:
            continue
        translation_name = _guide_resource_name(name, available_language)
        translation = package.joinpath(translation_name)
        if not translation.is_file():
            translation_name = name
            translation = package.joinpath(name)
        translations[available_language] = translation.read_text(encoding="utf-8")
        sources[available_language] = f"sopran.missions.kaguya/{translation_name}"
    page_path = doc_path or _PUBLIC_DOC_PATHS.get(name)
    doc_urls = public_doc_urls(page_path) if page_path is not None else {}
    return GuidePage(
        title=title,
        markdown=markdown,
        source=f"sopran.missions.kaguya/{resource_name}",
        url=doc_urls.get(language),
        urls=doc_urls,
        language=language,
        available_languages=GUIDE_LANGUAGES,
        translations=translations,
        sources=sources,
    )


def example_page(title: str, code: str) -> GuidePage:
    """Example page whose body is ``code`` in a Python block."""

    return GuidePage(
        title=title,
        markdown=f"# {title}\n\n```python\n{code.strip()}\n```\n",
        source="sopran.missions.kaguya.examples",
    )


def _guide_resource_name(name: str, language: str) -> str:
    if language == "en":
        return name
    path = Path(name)
    return f"{path.stem}.{language}{path.suffix}"


__all__ = ["GUIDE_LANGUAGES", "example_page", "read_guide"]
