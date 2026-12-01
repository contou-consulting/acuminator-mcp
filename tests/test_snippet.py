"""Snippet planting: the temp file's lifetime, claiming its diagnostics, and analyze_snippet end to end."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acuminator_mcp import analysis
from acuminator_mcp.report import Diagnostic
from acuminator_mcp.snippet import analyze_snippet, planted

_BARE = "public class Foo : PXGraph<Foo>\n{\n    public PXSelect<Bar> Bars;\n}\n"
_FULL_UNIT = "using PX.Data;\n\npublic class Foo : PXGraph<Foo>\n{\n    public PXSelect<Bar> Bars;\n}\n"


def _file_line_of(path: Path, text: str) -> int:
    """1-based line in the planted file that holds ``text``."""
    return path.read_text(encoding="utf-8").splitlines().index(text) + 1


def test_file_exists_inside_with_and_is_removed_after(tmp_path: Path) -> None:
    with planted(_BARE, tmp_path) as snippet:
        assert snippet.path.parent == tmp_path
        assert snippet.path.name.startswith("AcuminatorMcpSnippet_")
        assert snippet.path.exists()
    assert not snippet.path.exists()


def test_file_is_removed_when_body_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError), planted(_BARE, tmp_path) as snippet:
        raise RuntimeError("analysis failed")
    assert not snippet.path.exists()


@pytest.mark.parametrize("code", [_BARE, _FULL_UNIT], ids=["bare", "using"])
def test_claim_keeps_planted_hits_and_maps_lines_to_input(tmp_path: Path, code: str) -> None:
    target = "    public PXSelect<Bar> Bars;"
    input_line = code.splitlines().index(target) + 1
    with planted(code, tmp_path) as snippet:
        file_line = _file_line_of(snippet.path, target)
        claimed = snippet.claim(
            [
                Diagnostic(code="PX1000", file=str(snippet.path), line=file_line, column=5),
                Diagnostic(code="PX2000", file=str(tmp_path / "Other.cs"), line=file_line, column=5),
                Diagnostic(code="PX3000"),
            ]
        )

    assert [(d.code, d.file, d.line, d.column) for d in claimed] == [("PX1000", "snippet", input_line, 5)]


async def test_analyze_snippet_reports_only_snippet_locations(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    csproj = tmp_path / "Ref.csproj"
    csproj.write_text("<Project />", encoding="utf-8")
    target = "    public PXSelect<Bar> Bars;"

    async def fake_run_analysis(code_source: Path, *, output_json: Path, **kwargs) -> tuple[int, str]:
        [planted_file] = code_source.parent.glob("AcuminatorMcpSnippet_*.cs")
        row = _file_line_of(planted_file, target) - 1  # the runner reports 0-based positions
        report = {
            "codeSourceName": code_source.name,
            "totalDiagnosticsCount": 2,
            "projectReports": [
                {
                    "projectName": "Ref",
                    "reportDetails": {
                        "lines": [
                            f'PX1000: Snippet hit: "{planted_file}: ({row},4)-({row},10)"',
                            f'PX2000: Other hit: "{tmp_path / "Other.cs"}: (0,0)-(0,1)"',
                        ],
                    },
                }
            ],
        }
        output_json.write_text(json.dumps(report), encoding="utf-8")
        return 1, ""

    monkeypatch.setattr(analysis, "run_analysis", fake_run_analysis)

    result = await analyze_snippet(_BARE, reference_project_path=str(csproj))

    assert [loc for g in result.groups for loc in g.locations] == ["snippet:3:5"]
    assert result.code_source == f"snippet (ref: {csproj})"
    assert not list(tmp_path.glob("AcuminatorMcpSnippet_*.cs"))
