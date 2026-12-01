"""One Acuminator analysis run: invoke the runner, then parse its JSON report.

:func:`run` owns the temp directory the report is written to and the error
raised when the runner produces no report. It returns the raw
:class:`ParsedReport`, with the runner's WRN/ERR log lines in ``warnings``;
callers filter and summarize it themselves.

The runner invocation goes through the module attribute :data:`run_analysis`
(``runner.run_analysis`` in production). Tests monkeypatch it with a fake that
writes a fixture report to ``output_json``.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from acuminator_mcp import runner
from acuminator_mcp.report import ParsedReport, parse_report_file, runner_warnings
from acuminator_mcp.runner import AnalysisOptions

run_analysis = runner.run_analysis


class AnalysisError(RuntimeError):
    """Raised when the runner finishes without producing a JSON report."""


async def run(code_source: Path, options: AnalysisOptions | None = None) -> ParsedReport:
    """Analyze ``code_source`` (.csproj/.sln) with ``options`` and return the parsed report."""
    with tempfile.TemporaryDirectory(prefix="acuminator-mcp-") as tmp:
        report_path = Path(tmp) / "report.json"
        _, output = await run_analysis(code_source, output_json=report_path, options=options)
        if not report_path.exists():
            raise AnalysisError(f"Acuminator did not produce a JSON report. Runner output:\n{output}")
        parsed = parse_report_file(report_path)
    parsed.warnings = runner_warnings(output)
    return parsed
