"""Fetch Acuminator diagnostic documentation from the Acumatica/Acuminator repo.

Docs live at ``docs/diagnostics/<CODE>.md`` on the master branch. We fetch the
raw markdown on demand and cache it to disk so repeat lookups are free.
"""

from __future__ import annotations

import re

from acuminator_mcp.config import DOCS_RAW_URL, cache_root
from acuminator_mcp.download import DownloadError, fetch_cached

_CODE_PATTERN = re.compile(r"^PX\d{4}$")
_SECTION_PATTERN = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
# Top-level sections dropped unless ``full=True``. The incorrect-code example
# restates what the diagnostic message already says; Related Articles are links.
_TRIMMED_SECTIONS = frozenset({"example of incorrect code", "related articles"})


class DocsError(RuntimeError):
    """Raised when documentation can't be retrieved for a given diagnostic code."""


def _normalize_code(code: str) -> str:
    code = code.strip().upper()
    if not _CODE_PATTERN.match(code):
        raise DocsError(
            f"Invalid diagnostic code {code!r}. Expected the form PXNNNN, e.g. PX1014."
        )
    return code


def trim_docs(markdown: str) -> str:
    """Drop the top-level ``## `` sections in :data:`_TRIMMED_SECTIONS`."""
    headings = list(_SECTION_PATTERN.finditer(markdown))
    if not headings:
        return markdown
    kept: list[str] = [markdown[: headings[0].start()]]
    for i, h in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
        if h.group(1).strip().lower() not in _TRIMMED_SECTIONS:
            kept.append(markdown[h.start() : end])
    return "".join(kept).rstrip() + "\n"


async def get_diagnostic_docs(code: str, *, use_cache: bool = True, full: bool = False) -> str:
    """Return the markdown documentation for an Acuminator diagnostic code.

    Unless ``full`` is set, the incorrect-code example and related-articles
    sections are removed (see :func:`trim_docs`). The on-disk cache always
    holds the full document.

    Raises :class:`DocsError` if the code isn't documented upstream.
    """
    markdown = await _fetch_docs(code, use_cache=use_cache)
    return markdown if full else trim_docs(markdown)


async def _fetch_docs(code: str, *, use_cache: bool) -> str:
    normalized = _normalize_code(code)
    cache_path = cache_root() / "docs" / f"{normalized}.md"
    url = DOCS_RAW_URL.format(code=normalized)

    try:
        await fetch_cached(url, cache_path, timeout=30.0, use_cache=use_cache)
    except DownloadError as e:
        if e.not_found:
            raise DocsError(
                f"No documentation found for {normalized} at {url}. "
                "The diagnostic may not be publicly documented."
            ) from e
        raise DocsError(
            f"Failed to fetch docs for {normalized} (HTTP {e.status_code}) from {url}."
        ) from e

    return cache_path.read_text(encoding="utf-8")
