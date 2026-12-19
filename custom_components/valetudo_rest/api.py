"""Minimal async client for the Valetudo REST API (v2)."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)


# One SSE event (a whole map) is a few MB; a peer that never ends a line or an event must not fill the memory.
MAX_SSE_EVENT_BYTES = 50 * 1024 * 1024


class ValetudoError(Exception):
    """Generic API error."""


class ValetudoAuthError(ValetudoError):
    """Wrong or missing basic auth credentials."""


class ValetudoConnectionError(ValetudoError):
    """Robot not reachable."""


class ValetudoClient:
    """Talks to http://<host>/api/v2."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        host = host.strip().rstrip("/")
        if not host.startswith(("http://", "https://")):
            if host.count(":") > 1 and not host.startswith("["):
                host = f"[{host}]"  # IPv6 address, e.g. from zeroconf
            host = f"http://{host}"
        self.base_url = host
        self._session = session
        # own header: aiohttp.BasicAuth / auth= are deprecated in aiohttp 3.14
        self._headers: dict[str, str] = {}
        if username:
            token = base64.b64encode(f"{username}:{password or ''}".encode()).decode()
            self._headers["Authorization"] = f"Basic {token}"

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api/v2"

    async def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        timeout: float = 15,
        raw: bool = False,
    ) -> Any:
        url = f"{self.api_url}/{path.lstrip('/')}"
        try:
            async with self._session.request(
                method,
                url,
                json=body,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status == 401:
                    raise ValetudoAuthError("Authentication failed")
                if resp.status >= 400:
                    text = await resp.text()
                    raise ValetudoError(f"{method} {path} -> HTTP {resp.status}: {text[:300]}")
                if raw:
                    return await resp.read()
                text = await resp.text()
                if not text:
                    return None
                try:
                    return json.loads(text)
                except ValueError:
                    return text
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ValetudoConnectionError(f"{method} {url}: {err}") from err

    async def get(self, path: str, timeout: float = 15) -> Any:
        return await self._request("GET", path, timeout=timeout)

    async def get_raw(self, path: str, timeout: float = 15) -> bytes:
        return await self._request("GET", path, timeout=timeout, raw=True)

    async def put(self, path: str, body: Any = None, timeout: float = 15) -> Any:
        return await self._request("PUT", path, body=body, timeout=timeout)

    async def capability_get(self, capability: str, sub: str = "") -> Any:
        return await self.get(f"robot/capabilities/{capability}{'/' + sub if sub else ''}")

    async def capability_put(self, capability: str, body: Any = None, sub: str = "") -> Any:
        return await self.put(f"robot/capabilities/{capability}{'/' + sub if sub else ''}", body)

    async def sse(
        self,
        path: str,
        on_connect: Callable[[], Awaitable[None]] | None = None,
        read_timeout: float = 20,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Yield (event, data) tuples from a Valetudo SSE endpoint.

        Lines are split manually because a map payload can exceed aiohttp's readline limit.
        """
        url = f"{self.api_url}/{path.lstrip('/')}"
        try:
            async with self._session.get(
                url,
                headers={**self._headers, "Accept": "text/event-stream"},
                # Valetudo sends a keep-alive comment every 5 s: silence means a dead (half-open) connection
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=read_timeout),
            ) as resp:
                if resp.status == 401:
                    raise ValetudoAuthError("Authentication failed")
                if resp.status != 200:
                    raise ValetudoError(f"SSE {path} -> HTTP {resp.status}")
                if on_connect is not None:
                    # Valetudo only sends on change: let the caller fetch the current state once
                    await on_connect()

                buffer = b""
                event = "message"
                data_lines: list[str] = []
                data_size = 0
                async for chunk in resp.content.iter_any():
                    buffer += chunk
                    if len(buffer) + data_size > MAX_SSE_EVENT_BYTES:
                        raise ValetudoError(f"SSE {path}: event larger than {MAX_SSE_EVENT_BYTES} bytes")
                    while b"\n" in buffer:
                        line_b, buffer = buffer.split(b"\n", 1)
                        line = line_b.decode("utf-8", "replace").rstrip("\r")
                        if line == "":
                            if data_lines:
                                payload = "\n".join(data_lines)
                                try:
                                    yield event, json.loads(payload)
                                except ValueError:
                                    _LOGGER.debug("Ignoring non-JSON SSE payload on %s", path)
                            event = "message"
                            data_lines = []
                            data_size = 0
                        elif line.startswith(":"):
                            continue  # comment / heartbeat
                        elif line.startswith("event:"):
                            event = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].lstrip(" "))
                            data_size += len(line_b)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ValetudoConnectionError(f"SSE {url}: {err}") from err
