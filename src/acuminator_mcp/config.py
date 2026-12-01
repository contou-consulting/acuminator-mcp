from __future__ import annotations

import os
from pathlib import Path

DEFAULT_RUNNER_VERSION = "4.0.1"

RUNNER_RELEASE_URL = (
    "https://github.com/Acumatica/Acuminator/releases/download/"
    "v{version}/Acuminator.Runner.NetFramework.zip"
)

RUNNER_EXE_NAME = "Acuminator.Runner.NetFramework.exe"

DOCS_RAW_URL = (
    "https://raw.githubusercontent.com/Acumatica/Acuminator/refs/heads/master/docs/diagnostics/{code}.md"
)


def runner_version() -> str:
    """Return the runner release to use, read from the environment on each call."""
    return os.environ.get("ACUMINATOR_MCP_RUNNER_VERSION", DEFAULT_RUNNER_VERSION)


def cache_root() -> Path:
    """Return the cache root, read from the environment on each call.

    ``ACUMINATOR_MCP_CACHE`` wins, then ``%LOCALAPPDATA%\\acuminator-mcp``,
    then ``~/.cache/acuminator-mcp``.
    """
    override = os.environ.get("ACUMINATOR_MCP_CACHE")
    if override:
        return Path(override)
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata) / "acuminator-mcp"
    return Path.home() / ".cache" / "acuminator-mcp"


def reference_project_path() -> Path | None:
    """Return the configured Acumatica reference project, if any.

    Used by the snippet tool to supply the Acumatica Framework type environment.
    """
    value = os.environ.get("ACUMINATOR_MCP_REFERENCE_PROJECT")
    return Path(value) if value else None


def banned_apis_path() -> Path | None:
    """Custom banned-APIs file for PX1099 (``ACUMINATOR_MCP_BANNED_APIS``), if set."""
    value = os.environ.get("ACUMINATOR_MCP_BANNED_APIS")
    return Path(value) if value else None


def allowed_apis_path() -> Path | None:
    """Custom allowed-APIs file for PX1099 (``ACUMINATOR_MCP_ALLOWED_APIS``), if set."""
    value = os.environ.get("ACUMINATOR_MCP_ALLOWED_APIS")
    return Path(value) if value else None
