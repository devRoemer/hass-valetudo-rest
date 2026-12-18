"""SSE parser test against a local fake server (chunked, multi-line, large payload)."""

from __future__ import annotations

import json

import pytest
from aiohttp import web

from custom_components.valetudo_rest.api import ValetudoClient


@pytest.mark.enable_socket
async def test_sse_parsing(socket_enabled, aiohttp_client) -> None:
    big = {"__class": "ValetudoMap", "layers": [{"compressedPixels": list(range(60000))}]}
    attrs = [{"__class": "StatusStateAttribute", "value": "cleaning", "flag": "segment"}]

    async def handler(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b": heartbeat\n\n")
        payload = f"event: StateAttributesUpdated\ndata: {json.dumps(attrs)}\n\n".encode()
        for i in range(0, len(payload), 7):  # split into tiny chunks
            await resp.write(payload[i : i + 7])
        await resp.write(f"event: MapUpdated\r\ndata: {json.dumps(big)}\r\n\r\n".encode())
        return resp

    app = web.Application()
    app.router.add_get("/api/v2/robot/state/sse", handler)
    client = await aiohttp_client(app)

    api = ValetudoClient(client.session, str(client.make_url("")))
    got = [item async for item in api.sse("robot/state/sse")]
    assert got[0] == ("StateAttributesUpdated", attrs)
    assert got[1][0] == "MapUpdated"
    assert got[1][1] == big
