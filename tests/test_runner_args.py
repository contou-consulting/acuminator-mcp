"""Check the runner flags ``AnalysisOptions`` maps to and the command line ``run_analysis`` builds."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from acuminator_mcp import runner
from acuminator_mcp.runner import AnalysisOptions


class _FakeProc:
    returncode = 0

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""


@pytest.fixture
def captured_args(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def fake_ensure_runner() -> Path:
        return Path("cache") / "Acuminator.Runner.NetFramework.exe"

    async def fake_exec(*args, **kwargs) -> _FakeProc:
        calls.extend(args)
        return _FakeProc()

    monkeypatch.setattr(runner, "ensure_runner", fake_ensure_runner)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_default_options_map_to_no_flags() -> None:
    assert AnalysisOptions().to_args() == []


def test_every_option_maps_to_its_flag_in_order() -> None:
    banned = Path("p") / "banned.txt"
    allowed = Path("p") / "allowed.txt"
    options = AnalysisOptions(
        isv_mode=True,
        enable_px1007=True,
        disable_px1099=True,
        enable_info_diagnostics=True,
        disable_suppression=True,
        banned_apis_path=banned,
        allowed_apis_path=allowed,
        work_mode="report-and-generate",
    )
    assert options.to_args() == [
        "--isv-mode",
        "--enable-PX1007",
        "--disable-PX1099",
        "--enable-info-diagnostics",
        "--disable-suppression",
        "--banned-APIs-path",
        str(banned),
        "--allowed-APIs-path",
        str(allowed),
        "--work-mode",
        "report-and-generate",
    ]


async def test_run_analysis_appends_option_flags_after_fixed_args(captured_args: list[str]) -> None:
    project = Path("p") / "P.csproj"
    options = AnalysisOptions(isv_mode=True, disable_suppression=True, work_mode="report-and-generate")

    await runner.run_analysis(project, output_json=Path("t") / "r.json", options=options)

    assert captured_args[1] == str(project)
    fixed_end = captured_args.index("--output-absolute-paths-for-errors") + 1
    assert captured_args[fixed_end:] == options.to_args()


async def test_run_analysis_without_options_passes_no_option_flags(captured_args: list[str]) -> None:
    await runner.run_analysis(Path("p") / "P.csproj", output_json=Path("t") / "r.json")

    assert captured_args[-1] == "--output-absolute-paths-for-errors"
