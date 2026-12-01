"""Analysis runs end to end with a fake runner adapter in place of the real exe."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from acuminator_mcp import analysis, server
from acuminator_mcp.runner import AnalysisOptions


def _report_json(files_dir: str) -> str:
    """A runner report: two PX1075 hits grouped by ID and one ungrouped PX1014 hit."""
    return json.dumps(
        {
            "codeSourceName": "Proj.csproj",
            "totalDiagnosticsCount": 3,
            "projectReports": [
                {
                    "projectName": "Proj",
                    "reportDetails": {
                        "lines": [f'PX1014: DAC should have a primary key: "{files_dir}/Dac.cs: (11,4)-(11,16)"'],
                        "childrenGroups": [
                            {
                                "groupTitle": "PX1075",
                                "lines": [
                                    f'Event handlers should be protected virtual: "{files_dir}/Graph.cs: (68,22)-(68,23)"',
                                    f'Event handlers should be protected virtual: "{files_dir}/Graph.cs: (90,8)-(90,9)"',
                                ],
                            }
                        ],
                    },
                }
            ],
        }
    )


class _FakeRunner:
    """Stands in for ``runner.run_analysis``: records the call and writes ``report`` (if any)."""

    def __init__(self, report: str | None, output: str = "runner said something") -> None:
        self.report = report
        self.output = output
        self.code_source: Path | None = None
        self.output_json: Path | None = None
        self.options: AnalysisOptions | None = None

    async def __call__(
        self, code_source: Path, *, output_json: Path, options: AnalysisOptions | None = None
    ) -> tuple[int, str]:
        self.code_source = code_source
        self.output_json = output_json
        self.options = options
        if self.report is not None:
            output_json.write_text(self.report, encoding="utf-8")
        return 1, self.output


@pytest.fixture
def project(tmp_path: Path) -> Path:
    csproj = tmp_path / "Proj.csproj"
    csproj.write_text("<Project />", encoding="utf-8")
    return csproj


async def test_run_parses_report_into_diagnostics(monkeypatch: pytest.MonkeyPatch, project: Path) -> None:
    fake = _FakeRunner(_report_json(r"D:\src"))
    monkeypatch.setattr(analysis, "run_analysis", fake)

    parsed = await analysis.run(project, AnalysisOptions(isv_mode=True))

    assert fake.code_source == project
    assert fake.options == AnalysisOptions(isv_mode=True)
    assert parsed.total_diagnostics == 3
    assert sorted((d.code, d.line) for d in parsed.diagnostics) == [("PX1014", 12), ("PX1075", 69), ("PX1075", 91)]


async def test_missing_report_raises_with_runner_output(monkeypatch: pytest.MonkeyPatch, project: Path) -> None:
    monkeypatch.setattr(analysis, "run_analysis", _FakeRunner(None, output="MSBuild failed to load Proj"))

    with pytest.raises(analysis.AnalysisError, match="MSBuild failed to load Proj"):
        await analysis.run(project)


@pytest.mark.parametrize("report", [_report_json(r"D:\src"), None])
async def test_temp_dir_is_removed(monkeypatch: pytest.MonkeyPatch, project: Path, report: str | None) -> None:
    fake = _FakeRunner(report)
    monkeypatch.setattr(analysis, "run_analysis", fake)

    with contextlib.suppress(analysis.AnalysisError):
        await analysis.run(project)

    assert fake.output_json is not None
    assert not fake.output_json.parent.exists()


async def test_analyze_project_returns_summary_relative_to_project(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    fake = _FakeRunner(_report_json(str(project.parent)))
    monkeypatch.setattr(analysis, "run_analysis", fake)

    result = await server.analyze_project(str(project), disable_suppression=True)

    assert fake.options == AnalysisOptions(disable_suppression=True)
    assert result.code_source == str(project)
    assert result.total_diagnostics == 3
    assert result.counts_by_code == {"PX1014": 1, "PX1075": 2}
    assert [(g.code, g.locations) for g in result.groups] == [
        ("PX1075", ["Graph.cs:69:23", "Graph.cs:91:9"]),
        ("PX1014", ["Dac.cs:12:5"]),
    ]
    assert result.truncated is False


async def test_analyze_project_turns_its_params_into_options(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    banned = project.parent / "banned.txt"
    allowed = project.parent / "allowed.txt"
    banned.write_text("", encoding="utf-8")
    allowed.write_text("", encoding="utf-8")
    fake = _FakeRunner(_report_json(str(project.parent)))
    monkeypatch.setattr(analysis, "run_analysis", fake)

    await server.analyze_project(
        str(project),
        isv_mode=True,
        enable_px1007=True,
        disable_px1099=True,
        enable_info_diagnostics=True,
        disable_suppression=True,
        banned_apis_path=str(banned),
        allowed_apis_path=str(allowed),
    )

    assert fake.options == AnalysisOptions(
        isv_mode=True,
        enable_px1007=True,
        disable_px1099=True,
        enable_info_diagnostics=True,
        disable_suppression=True,
        banned_apis_path=banned,
        allowed_apis_path=allowed,
    )
