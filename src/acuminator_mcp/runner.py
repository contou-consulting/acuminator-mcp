"""Acquire and invoke the Acuminator console runner.

The runner is distributed only as a GitHub release asset (not on NuGet). We
download the pinned version on first use, cache it under
``%LOCALAPPDATA%\\acuminator-mcp\\runner\\v<ver>``, and invoke it as a subprocess.

The runner requires .NET Framework 4.8 (Windows only).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

from acuminator_mcp.config import (
    RUNNER_EXE_NAME,
    RUNNER_RELEASE_URL,
    cache_root,
    runner_version,
)
from acuminator_mcp.download import DownloadError, fetch_cached


class RunnerError(RuntimeError):
    """Raised when the Acuminator runner cannot be acquired or invoked."""


def _runner_cache() -> Path:
    return cache_root() / "runner"


def _version_dir(version: str) -> Path:
    return _runner_cache() / f"v{version}"


def _exe_path(version: str) -> Path:
    return _version_dir(version) / RUNNER_EXE_NAME


def is_runner_cached(version: str | None = None) -> bool:
    return _exe_path(version or runner_version()).is_file()


async def ensure_runner(version: str | None = None) -> Path:
    """Download and extract the runner if not already cached. Returns the exe path."""
    version = version or runner_version()
    exe = _exe_path(version)
    if exe.is_file():
        return exe

    if sys.platform != "win32":
        raise RunnerError(
            "Acuminator runner requires Windows + .NET Framework 4.8. "
            f"Current platform: {sys.platform}."
        )

    url = RUNNER_RELEASE_URL.format(version=version)
    dest_dir = _version_dir(version)
    zip_path = dest_dir / "runner.zip"

    try:
        await fetch_cached(url, zip_path, timeout=300.0)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(dest_dir)
    except DownloadError as e:
        raise RunnerError(
            f"Failed to download Acuminator runner v{version} from {url} "
            f"(HTTP {e.status_code}). Check that the release exists."
        ) from e
    finally:
        zip_path.unlink(missing_ok=True)

    if not exe.is_file():
        raise RunnerError(
            f"Runner exe not found after extraction. Expected at {exe}. "
            "The release zip layout may have changed."
        )
    return exe


@dataclass(frozen=True)
class AnalysisOptions:
    """Analysis settings that map onto Acuminator runner flags.

    ``work_mode`` is one of ``report-errors`` (default), ``generate-suppressions``
    or ``report-and-generate``; the latter two write ``<Project>.acuminator``
    suppression files next to the analyzed project(s).
    """

    isv_mode: bool = False
    enable_px1007: bool = False
    disable_px1099: bool = False
    enable_info_diagnostics: bool = False
    disable_suppression: bool = False
    banned_apis_path: Path | None = None
    allowed_apis_path: Path | None = None
    work_mode: str = "report-errors"

    def to_args(self) -> list[str]:
        """The runner flags for these options; defaults produce no flags."""
        args: list[str] = []
        if self.isv_mode:
            args.append("--isv-mode")
        if self.enable_px1007:
            args.append("--enable-PX1007")
        if self.disable_px1099:
            args.append("--disable-PX1099")
        if self.enable_info_diagnostics:
            args.append("--enable-info-diagnostics")
        if self.disable_suppression:
            args.append("--disable-suppression")
        if self.banned_apis_path is not None:
            args += ["--banned-APIs-path", str(self.banned_apis_path)]
        if self.allowed_apis_path is not None:
            args += ["--allowed-APIs-path", str(self.allowed_apis_path)]
        if self.work_mode != "report-errors":
            args += ["--work-mode", self.work_mode]
        return args


async def run_analysis(
    code_source: Path,
    *,
    output_json: Path,
    options: AnalysisOptions | None = None,
    verbosity: str = "Warning",
    extra_args: list[str] | None = None,
    timeout_seconds: float = 600.0,
) -> tuple[int, str]:
    """Run Acuminator on ``code_source`` (csproj/sln), writing JSON to ``output_json``.

    Returns ``(exit_code, stderr_text)``. The runner exits non-zero when diagnostics
    are reported — that's not necessarily an error. Callers should still attempt to
    parse the JSON and surface diagnostics.
    """
    exe = await ensure_runner()
    options = options or AnalysisOptions()

    args: list[str] = [
        str(exe),
        str(code_source),
        "--format",
        "json",
        "-f",
        str(output_json),
        "--non-interactive",
        "--verbosity",
        verbosity,
        "--output-absolute-paths-for-errors",
        *options.to_args(),
    ]
    if extra_args:
        args.extend(extra_args)

    env = os.environ.copy()

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=timeout_seconds
        )
    except asyncio.TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise RunnerError(
            f"Acuminator runner timed out after {timeout_seconds}s on {code_source}"
        ) from e

    stderr_text = stderr_bytes.decode(errors="replace") if stderr_bytes else ""
    stdout_text = stdout_bytes.decode(errors="replace") if stdout_bytes else ""
    combined = (stderr_text + "\n" + stdout_text).strip()
    return proc.returncode or 0, combined


def clear_cache(version: str | None = None) -> None:
    """Remove cached runner(s). Useful for forcing a re-download."""
    target = _version_dir(version) if version else _runner_cache()
    if target.exists():
        shutil.rmtree(target)
