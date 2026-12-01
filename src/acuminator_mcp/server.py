"""FastMCP stdio server exposing Acuminator static analysis.

Tools:
  * ``analyze_project`` — run Acuminator against a .csproj / .sln path.
  * ``analyze_snippet`` — analyze a raw C# snippet using a configured reference project.
  * ``generate_suppressions`` — analyze and write ``<Project>.acuminator`` suppression files.
  * ``get_diagnostic_docs`` — fetch markdown docs for a PXNNNN diagnostic code.

All tools are declared with ``structured_output=False`` and return a string:
analysis results go back as compact JSON (:func:`report.to_json`) and no
``outputSchema`` is attached to the tool definitions, which keeps both the
per-session schema cost and the per-call result cost low.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from acuminator_mcp import analysis, runner, snippet, suppression
from acuminator_mcp.config import allowed_apis_path, banned_apis_path, runner_version
from acuminator_mcp.docs import get_diagnostic_docs
from acuminator_mcp.report import (
    DEFAULT_MAX_DIAGNOSTICS,
    AnalysisResult,
    filter_by_files,
    summarize,
    to_json,
)
from acuminator_mcp.runner import AnalysisOptions

mcp = FastMCP("acuminator-mcp")

_STANDARD_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)

# generate_suppressions writes into the user's source tree.
_WRITING_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=True,
)

_RESULT_SHAPE = (
    "Returns JSON {status: clean|issues, total_diagnostics, counts_by_code, "
    "groups: [{code, message, locations: ['path:line:col'], more}]}; truncated, "
    "outside_filter and warnings appear only when they apply."
)

_ProjectPath = Annotated[str, Field(description="Absolute path to a .csproj or .sln file.")]
_MaxDiagnostics = Annotated[
    int,
    Field(default=DEFAULT_MAX_DIAGNOSTICS, ge=0, description="Cap on locations returned across all groups."),
]
_IsvMode = Annotated[
    bool,
    Field(default=False, description="ISV mode: stricter analysis, some warnings become errors."),
]


Switch = Literal["enable_px1007", "disable_px1099", "info_diagnostics"]
_Switches = Annotated[
    list[Switch] | None,
    Field(
        default=None,
        description="Rarely needed: enable_px1007 requires XML docs on DACs/DAC fields; "
        "disable_px1099 turns off banned-API checks; info_diagnostics adds Info severity.",
    ),
]


class SuppressionResult(AnalysisResult):
    suppression_files: list[str]
    project_files_modified: list[str] = Field(default_factory=list)


def _validate_code_source(project_path: str) -> Path:
    src = Path(project_path)
    if not src.exists():
        raise FileNotFoundError(f"Project path does not exist: {src}")
    if src.suffix.lower() not in {".csproj", ".sln"}:
        raise ValueError(
            f"Unsupported code source: {src}. Acuminator only accepts .csproj or .sln."
        )
    return src


def _existing_file(path: Path | None, env_var: str) -> Path | None:
    if path is not None and not path.is_file():
        raise FileNotFoundError(f"{env_var} names a file that does not exist: {path}")
    return path


def _options(
    isv_mode: bool,
    switches: list[Switch] | None,
    *,
    disable_suppression: bool = False,
    work_mode: str = "report-errors",
) -> AnalysisOptions:
    on = set(switches or ())
    return AnalysisOptions(
        isv_mode=isv_mode,
        enable_px1007="enable_px1007" in on,
        disable_px1099="disable_px1099" in on,
        enable_info_diagnostics="info_diagnostics" in on,
        disable_suppression=disable_suppression,
        banned_apis_path=_existing_file(banned_apis_path(), "ACUMINATOR_MCP_BANNED_APIS"),
        allowed_apis_path=_existing_file(allowed_apis_path(), "ACUMINATOR_MCP_ALLOWED_APIS"),
        work_mode=work_mode,
    )


async def _announce(ctx: Context | None, target: str) -> None:
    """Tell the client why the call is slow: first-use download, then compilation."""
    if ctx is None:
        return
    messages = []
    if not runner.is_runner_cached():
        messages.append(f"Downloading the Acuminator runner v{runner_version()} (first use only).")
    messages.append(f"Running Acuminator on {target}; it compiles the project, so expect 10 s or more.")
    # A Context outside a live request (a direct mcp.call_tool) raises ValueError.
    with contextlib.suppress(ValueError):
        for message in messages:
            await ctx.info(message)
            await ctx.report_progress(0, message=message)


async def _analyze(
    src: Path,
    options: AnalysisOptions,
    *,
    max_diagnostics: int,
    files: list[str] | None = None,
) -> AnalysisResult:
    parsed = await analysis.run(src, options)
    diagnostics, outside = (
        filter_by_files(parsed.diagnostics, files, src.parent) if files else (parsed.diagnostics, 0)
    )
    return summarize(
        diagnostics,
        code_source=src.name,
        base_dir=src.parent,
        max_diagnostics=max_diagnostics,
        outside_filter=outside,
        warnings=parsed.warnings,
    )


@mcp.tool(
    description=(
        "Run Acuminator static analysis on an Acumatica .csproj or .sln. Pass files to "
        "report only the files you changed. " + _RESULT_SHAPE + " Paths are relative to "
        "the project/solution folder; each group lists up to 10 locations, more counts the rest."
    ),
    annotations=_STANDARD_ANNOTATIONS,
    structured_output=False,
)
async def analyze_project(
    project_path: _ProjectPath,
    files: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="Only report these files: paths or globs relative to the project folder "
            "(or absolute); a folder matches everything under it.",
        ),
    ] = None,
    isv_mode: _IsvMode = False,
    disable_suppression: Annotated[
        bool,
        Field(default=False, description="Also report diagnostics hidden by .acuminator files or suppression comments."),
    ] = False,
    max_diagnostics: _MaxDiagnostics = DEFAULT_MAX_DIAGNOSTICS,
    switches: _Switches = None,
    ctx: Context | None = None,
) -> str:
    src = _validate_code_source(project_path)
    options = _options(isv_mode, switches, disable_suppression=disable_suppression)
    await _announce(ctx, src.name)
    return to_json(await _analyze(src, options, max_diagnostics=max_diagnostics, files=files))


@mcp.tool(
    description=(
        "WRITES FILES. Record every current Acuminator diagnostic in <Project>.acuminator "
        "suppression files (created, or extended, next to each project; a missing "
        "<AdditionalFiles> item is added to the .csproj) so later analyze_project runs "
        "report only new issues. Use to baseline a legacy project. Returns status, "
        "total_diagnostics, counts_by_code (what was suppressed), suppression_files and "
        "project_files_modified; set max_diagnostics to also list locations."
    ),
    annotations=_WRITING_ANNOTATIONS,
    structured_output=False,
)
async def generate_suppressions(
    project_path: _ProjectPath,
    isv_mode: _IsvMode = False,
    max_diagnostics: Annotated[
        int,
        Field(default=0, ge=0, description="Locations to list; 0 returns counts only."),
    ] = 0,
    switches: _Switches = None,
    ctx: Context | None = None,
) -> str:
    src = _validate_code_source(project_path)
    options = _options(isv_mode, switches, work_mode="report-and-generate")
    suppression_files, modified = suppression.ensure_suppression_setup(src)
    await _announce(ctx, src.name)
    result = await _analyze(src, options, max_diagnostics=max_diagnostics)
    return to_json(
        SuppressionResult(
            **result.model_dump(),
            suppression_files=[str(p) for p in suppression_files],
            project_files_modified=[str(p) for p in modified],
        )
    )


@mcp.tool(
    description=(
        "Run Acuminator on a raw C# snippet, compiled inside an Acumatica reference project "
        "so PX types resolve (auto-discovered from the server's working directory unless "
        "reference_project_path or ACUMINATOR_MCP_REFERENCE_PROJECT is set). Locations are "
        "'snippet:line:col' against the code sent. Compiler errors are NOT reported: code "
        "that does not compile can come back clean. " + _RESULT_SHAPE
    ),
    annotations=_STANDARD_ANNOTATIONS,
    structured_output=False,
)
async def analyze_snippet(
    code: Annotated[
        str,
        Field(description="C# code; a bare class is enough (PX.Data/PX.Objects usings and a namespace are added)."),
    ],
    reference_project_path: Annotated[
        str | None,
        Field(default=None, description="Absolute path to the reference .csproj."),
    ] = None,
    isv_mode: _IsvMode = False,
    max_diagnostics: _MaxDiagnostics = DEFAULT_MAX_DIAGNOSTICS,
    ctx: Context | None = None,
) -> str:
    await _announce(ctx, "the reference project")
    return to_json(
        await snippet.analyze_snippet(
            code,
            reference_project_path=reference_project_path,
            isv_mode=isv_mode,
            max_diagnostics=max_diagnostics,
        )
    )


@mcp.tool(
    name="get_diagnostic_docs",
    description=(
        "Fetch the official Acuminator documentation (markdown) for a diagnostic code "
        "like PX1014. Analysis results already carry each diagnostic's message; call "
        "this only when the message is not enough to fix the issue."
    ),
    annotations=_STANDARD_ANNOTATIONS,
    structured_output=False,
)
async def get_diagnostic_docs_tool(
    code: Annotated[str, Field(description="Diagnostic code in the form PXNNNN, e.g. PX1014.")],
    full: Annotated[
        bool,
        Field(
            default=False,
            description="Return the whole document, including the incorrect-code example and related articles.",
        ),
    ] = False,
) -> str:
    return await get_diagnostic_docs(code, full=full)


def _strip_titles(schema: Any) -> None:
    """Drop pydantic's auto-generated ``title`` on every schema node: it only
    restates the property name and is sent to the model each session. A
    property *named* title maps to a dict, not a str, so it is kept."""
    if isinstance(schema, dict):
        if isinstance(schema.get("title"), str):
            del schema["title"]
        for value in schema.values():
            _strip_titles(value)
    elif isinstance(schema, list):
        for item in schema:
            _strip_titles(item)


for _tool in mcp._tool_manager.list_tools():
    _strip_titles(_tool.parameters)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
