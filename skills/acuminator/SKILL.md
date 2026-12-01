---
name: acuminator
description: Run Acuminator static analysis through the acuminator MCP tools. Use after writing or changing Acumatica C# (a DAC, graph, graph extension or attribute), when asked to run Acuminator or check for PX#### diagnostics, when a PX#### code needs explaining, or to baseline a legacy project so only new diagnostics are reported.
---

# Acuminator

Four tools, all Windows-only (the runner is .NET Framework 4.8): `analyze_project`, `analyze_snippet`, `get_diagnostic_docs`, `generate_suppressions`. A run compiles the project, so expect 10 s or more per call; batch edits before re-running.

## Checking code you wrote or changed

1. Find the `.csproj` that owns the files (or the `.sln`). Run `analyze_project` on it with `files` set to the files you touched (paths relative to the project folder, globs, or a folder). The rest of a legacy project is usually already known; `outside_filter` says how many diagnostics the filter hid.
2. Read `status` and `counts_by_code` first, then `groups`. Each group is one `(code, message)` with up to 10 `locations` as `path:line:col`; `more` counts the ones not listed. The message is usually enough to fix the issue. Call `get_diagnostic_docs` only for a code whose message leaves the fix unclear.
3. Done when a re-run with the same `files` returns `"status": "clean"`.

`truncated: true` means some locations were left out (per-group cap or `max_diagnostics`); `counts_by_code` is still complete. Narrow `files` to see the rest.

`warnings` carries the runner's own load errors (MSBuild could not load a project or reference). Results from a run with warnings may be incomplete: report them to the user rather than treating the run as clean.

## Checking a snippet before it exists in the project

`analyze_snippet` compiles a C# fragment inside a reference project so `PX.Data` types resolve. Pass the project's `.csproj` as `reference_project_path` when the server's working directory is not inside the repo. A bare DAC or graph class is enough: usings and a namespace are added, and locations come back as `snippet:line:col` against the text you sent. It writes and deletes a temp `.cs` file in that project's folder.

Acuminator does not report compiler errors. A snippet with a typo or a missing type can come back `clean`, so a clean result only means "no Acuminator rule fired", not "this compiles".

## Baselining a legacy project

`generate_suppressions` **writes files**: it records every current diagnostic in `<Project>.acuminator` next to each project (creating the file and adding an `<AdditionalFiles>` item to the `.csproj` when missing), so later `analyze_project` runs report only new issues. It returns counts only; set `max_diagnostics` if you need the locations. Tell the user which files it changed and that they belong in the commit. To see what a suppression file hides, run `analyze_project` with `disable_suppression: true`.

## Rarely needed

`switches` turns on `enable_px1007` (XML docs on DACs), `disable_px1099` (banned APIs off) or `info_diagnostics`. Custom PX1099 banned/allowed API lists come from the `ACUMINATOR_MCP_BANNED_APIS` / `ACUMINATOR_MCP_ALLOWED_APIS` environment variables on the server, not from a tool argument.
