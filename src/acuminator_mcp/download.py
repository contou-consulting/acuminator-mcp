"""Download a URL into the on-disk cache, once.

Both the runner zip and the diagnostic docs are fetched through
:func:`fetch_cached`: return the cached file if present, otherwise GET the URL
and write it atomically, so a cache file is either complete or absent.

Tests substitute the HTTP transport by setting :data:`transport` (for example
to an ``httpx.MockTransport``); production leaves it ``None``.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import httpx

transport: httpx.AsyncBaseTransport | None = None
"""HTTP transport for every download; ``None`` means httpx's real network transport."""


class DownloadError(RuntimeError):
    """Raised when a download answers with a status other than 200."""

    def __init__(self, url: str, status_code: int) -> None:
        super().__init__(f"GET {url} returned HTTP {status_code}.")
        self.url = url
        self.status_code = status_code

    @property
    def not_found(self) -> bool:
        return self.status_code == 404


async def fetch_cached(url: str, dest: Path, *, timeout: float, use_cache: bool = True) -> Path:
    """Return ``dest``, downloading ``url`` into it first unless it is already cached.

    With ``use_cache=False`` the file is downloaded again and replaces the
    cached copy. Raises :class:`DownloadError` on a non-200 response; the cache
    is left untouched.
    """
    if use_cache and dest.is_file():
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".part", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            async with (
                httpx.AsyncClient(follow_redirects=True, timeout=timeout, transport=transport) as client,
                client.stream("GET", url) as resp,
            ):
                if resp.status_code != 200:
                    raise DownloadError(url, resp.status_code)
                async for chunk in resp.aiter_bytes(chunk_size=1 << 16):
                    f.write(chunk)
        os.replace(tmp_path, dest)
    finally:
        tmp_path.unlink(missing_ok=True)
    return dest
