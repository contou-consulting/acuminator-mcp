"""Cached download, and runner acquisition through it, against an in-memory HTTP transport."""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

from acuminator_mcp import download, runner
from acuminator_mcp.config import RUNNER_EXE_NAME, RUNNER_RELEASE_URL, cache_root, runner_version
from acuminator_mcp.download import DownloadError, fetch_cached

_URL = "https://example.test/file.bin"


class _Server:
    """Answers each GET from ``responses`` by URL (404 otherwise) and records it in ``calls``."""

    def __init__(self) -> None:
        self.responses: dict[str, tuple[int, bytes]] = {}
        self.calls: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(str(request.url))
        status, body = self.responses.get(str(request.url), (404, b""))
        return httpx.Response(status, content=body)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Server:
    """Cache under ``tmp_path``; downloads go to an in-memory server."""
    monkeypatch.setenv("ACUMINATOR_MCP_CACHE", str(tmp_path))
    srv = _Server()
    monkeypatch.setattr(download, "transport", httpx.MockTransport(srv.handle))
    return srv


def test_cache_root_and_runner_version_follow_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ACUMINATOR_MCP_CACHE", str(tmp_path))
    monkeypatch.setenv("ACUMINATOR_MCP_RUNNER_VERSION", "9.9.9")
    assert cache_root() == tmp_path
    assert runner_version() == "9.9.9"
    monkeypatch.delenv("ACUMINATOR_MCP_RUNNER_VERSION")
    assert runner_version() == "4.0.1"


async def test_cache_hit_makes_no_request(server: _Server, tmp_path: Path) -> None:
    dest = tmp_path / "file.bin"
    dest.write_bytes(b"cached")

    assert await fetch_cached(_URL, dest, timeout=5.0) == dest
    assert dest.read_bytes() == b"cached"
    assert server.calls == []


async def test_miss_downloads_and_writes(server: _Server, tmp_path: Path) -> None:
    server.responses[_URL] = (200, b"payload")
    dest = tmp_path / "sub" / "file.bin"

    assert await fetch_cached(_URL, dest, timeout=5.0) == dest
    assert dest.read_bytes() == b"payload"
    assert server.calls == [_URL]
    assert list(dest.parent.iterdir()) == [dest], "no temp file left behind"


async def test_use_cache_false_replaces_cached_file(server: _Server, tmp_path: Path) -> None:
    server.responses[_URL] = (200, b"fresh")
    dest = tmp_path / "file.bin"
    dest.write_bytes(b"stale")

    await fetch_cached(_URL, dest, timeout=5.0, use_cache=False)
    assert dest.read_bytes() == b"fresh"
    assert server.calls == [_URL]


@pytest.mark.parametrize(("status", "not_found"), [(404, True), (500, False)])
async def test_non_200_raises_and_leaves_cache_untouched(
    server: _Server, tmp_path: Path, status: int, not_found: bool
) -> None:
    server.responses[_URL] = (status, b"error page")
    dest = tmp_path / "file.bin"

    with pytest.raises(DownloadError) as info:
        await fetch_cached(_URL, dest, timeout=5.0)
    assert info.value.status_code == status
    assert info.value.url == _URL
    assert info.value.not_found is not_found
    assert str(status) in str(info.value) and _URL in str(info.value)
    assert list(tmp_path.iterdir()) == [], "neither the file nor a temp file is written"


def _runner_zip(*names: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, b"MZ")
    return buf.getvalue()


@pytest.fixture
def on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")


async def test_ensure_runner_downloads_extracts_and_returns_exe(
    server: _Server, tmp_path: Path, on_windows: None
) -> None:
    url = RUNNER_RELEASE_URL.format(version="1.2.3")
    server.responses[url] = (200, _runner_zip(RUNNER_EXE_NAME, "Acuminator.Analyzers.dll"))

    exe = await runner.ensure_runner("1.2.3")

    version_dir = tmp_path / "runner" / "v1.2.3"
    assert exe == version_dir / RUNNER_EXE_NAME
    assert exe.read_bytes() == b"MZ"
    assert (version_dir / "Acuminator.Analyzers.dll").is_file()
    assert sorted(p.name for p in version_dir.iterdir()) == ["Acuminator.Analyzers.dll", RUNNER_EXE_NAME], (
        "the downloaded zip is removed after extraction"
    )
    assert runner.is_runner_cached("1.2.3")

    assert await runner.ensure_runner("1.2.3") == exe
    assert server.calls == [url], "a cached runner is not downloaded again"


async def test_ensure_runner_http_error_raises_runner_error(server: _Server, on_windows: None) -> None:
    with pytest.raises(runner.RunnerError, match=r"Failed to download Acuminator runner v1\.2\.3 .*\(HTTP 404\)"):
        await runner.ensure_runner("1.2.3")


async def test_ensure_runner_missing_exe_after_extract(server: _Server, on_windows: None) -> None:
    server.responses[RUNNER_RELEASE_URL.format(version="1.2.3")] = (200, _runner_zip("Something.Else.exe"))

    with pytest.raises(runner.RunnerError, match="Runner exe not found after extraction"):
        await runner.ensure_runner("1.2.3")


async def test_ensure_runner_off_windows_raises(server: _Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    with pytest.raises(runner.RunnerError, match="requires Windows"):
        await runner.ensure_runner("1.2.3")
    assert server.calls == []


def test_clear_cache_removes_one_version_or_all(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ACUMINATOR_MCP_CACHE", str(tmp_path))
    for version in ("1.0.0", "2.0.0"):
        (tmp_path / "runner" / f"v{version}").mkdir(parents=True)

    runner.clear_cache("1.0.0")
    assert [p.name for p in (tmp_path / "runner").iterdir()] == ["v2.0.0"]
    runner.clear_cache()
    assert not (tmp_path / "runner").exists()
