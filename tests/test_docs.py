from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from acuminator_mcp import download
from acuminator_mcp.config import DOCS_RAW_URL
from acuminator_mcp.docs import DocsError, get_diagnostic_docs, trim_docs

_FULL_DOC = (
    "# PX1069\n\n## Summary\n\n| Code | Short |\n|---|---|\n| PX1069 | x |\n\n"
    "## Diagnostic Description\n\nBody.\n\n### Nested\n\n#### Example of Incorrect Code\n\nkept, nested\n\n"
    "## Example of Incorrect Code\n\n```csharp\nbad\n```\n\n"
    "## Example of Code Fix\n\n```csharp\ngood\n```\n\n"
    "## Related Articles\n\n- link\n"
)


def test_trim_docs_drops_only_top_level_noise_sections() -> None:
    trimmed = trim_docs(_FULL_DOC)
    assert "## Summary" in trimmed
    assert "## Diagnostic Description" in trimmed
    assert "#### Example of Incorrect Code\n\nkept, nested" in trimmed
    assert "## Example of Code Fix" in trimmed and "good" in trimmed
    assert "\n## Example of Incorrect Code" not in trimmed
    assert "bad" not in trimmed
    assert "Related Articles" not in trimmed
    assert trimmed.endswith("```\n")


def test_trim_docs_without_sections_is_identity() -> None:
    assert trim_docs("# PX1014\n\nContent.\n") == "# PX1014\n\nContent.\n"


def test_invalid_code_raises() -> None:
    import asyncio

    async def _run() -> None:
        with pytest.raises(DocsError):
            await get_diagnostic_docs("not-a-code")

    asyncio.run(_run())


def _serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: int, body: str = "") -> list[str]:
    """Point the cache at ``tmp_path`` and answer every GET with ``status``; return the requested URLs."""
    monkeypatch.setenv("ACUMINATOR_MCP_CACHE", str(tmp_path))
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(status, text=body)

    monkeypatch.setattr(download, "transport", httpx.MockTransport(handler))
    return calls


async def test_docs_are_fetched_and_cached(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _serve(monkeypatch, tmp_path, 200, _FULL_DOC)

    md1 = await get_diagnostic_docs("px1069")
    md2 = await get_diagnostic_docs("PX1069")
    md_full = await get_diagnostic_docs("PX1069", full=True)

    assert md1 == md2 == trim_docs(_FULL_DOC)
    assert md_full == _FULL_DOC, "full=True returns the untrimmed document"
    assert calls == [DOCS_RAW_URL.format(code="PX1069")], "Later calls should be served from disk cache"
    cached = tmp_path / "docs" / "PX1069.md"
    assert cached.read_text(encoding="utf-8") == _FULL_DOC, "cache holds the full doc"


async def test_use_cache_false_downloads_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _serve(monkeypatch, tmp_path, 200, _FULL_DOC)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "PX1069.md").write_text("stale\n", encoding="utf-8")

    assert await get_diagnostic_docs("PX1069", use_cache=False, full=True) == _FULL_DOC
    assert len(calls) == 1
    assert (tmp_path / "docs" / "PX1069.md").read_text(encoding="utf-8") == _FULL_DOC


async def test_404_raises_docs_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _serve(monkeypatch, tmp_path, 404, "Not Found")

    with pytest.raises(DocsError, match="No documentation found for PX9999"):
        await get_diagnostic_docs("PX9999")
    assert not (tmp_path / "docs" / "PX9999.md").exists()


async def test_server_error_raises_docs_error_with_status(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _serve(monkeypatch, tmp_path, 500)

    with pytest.raises(DocsError, match=r"Failed to fetch docs for PX1014 \(HTTP 500\)"):
        await get_diagnostic_docs("PX1014")
