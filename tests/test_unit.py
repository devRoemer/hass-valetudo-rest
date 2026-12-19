"""Unit tests: API client, map rendering, map utils, coordinator helpers."""

from __future__ import annotations

import io
import json
import zlib

import pytest
from aiohttp import web
from PIL import Image

from custom_components.valetudo_rest.api import (
    ValetudoAuthError,
    ValetudoClient,
    ValetudoConnectionError,
    ValetudoError,
)
from custom_components.valetudo_rest.coordinator import ValetudoCoordinator, ValetudoData
from custom_components.valetudo_rest.map_render import MAX_SIDE, _embed, _empty_png, render_map_png
from custom_components.valetudo_rest import api as api_module, map_utils
from custom_components.valetudo_rest.map_utils import (
    approximate_segment,
    extract_and_parse_map,
    extract_map_from_image,
    unpack_pixels,
)

from .fake_valetudo import MAPS

pytestmark = pytest.mark.enable_socket


# ------------------------------------------------------------------ API client
@pytest.fixture
async def api_server(aiohttp_client, socket_enabled):
    seen: dict = {}

    async def json_ok(request):
        seen["auth"] = request.headers.get("Authorization")
        return web.json_response({"ok": True})

    async def put_echo(request):
        seen["put"] = await request.json()
        return web.Response(text="")

    app = web.Application()
    app.router.add_get("/api/v2/json", json_ok)
    app.router.add_get("/api/v2/text", _reply(text="plain"))
    app.router.add_get("/api/v2/empty", _reply(text=""))
    app.router.add_get("/api/v2/raw", _reply(body=b"\x89PNG"))
    app.router.add_get("/api/v2/401", _reply(status=401))
    app.router.add_get("/api/v2/500", _reply(status=500, text="boom"))
    app.router.add_put("/api/v2/robot/capabilities/X/preset", put_echo)
    app.router.add_get("/api/v2/sse401", _reply(status=401))
    app.router.add_get("/api/v2/sse500", _reply(status=500))
    client = await aiohttp_client(app)
    return client, seen


def _reply(**kw):
    async def handler(request):
        return web.Response(**kw)

    return handler


def _api(client, **kw) -> ValetudoClient:
    return ValetudoClient(client.session, f"{client.host}:{client.port}", **kw)


async def test_api_responses(api_server) -> None:
    client, seen = api_server
    api = _api(client)
    assert api.base_url.startswith("http://")
    assert await api.get("json") == {"ok": True}
    assert seen["auth"] is None
    assert await api.get("/text") == "plain"
    assert await api.get("empty") is None
    assert await api.get_raw("raw") == b"\x89PNG"
    await api.capability_put("X", {"name": "max"}, "preset")
    assert seen["put"] == {"name": "max"}


async def test_api_basic_auth_header(api_server) -> None:
    client, seen = api_server
    await _api(client, username="user", password="pä:ss").get("json")
    import base64

    assert seen["auth"] == "Basic " + base64.b64encode("user:pä:ss".encode()).decode()


async def test_api_errors(api_server) -> None:
    client, _ = api_server
    api = _api(client)
    with pytest.raises(ValetudoAuthError):
        await api.get("401")
    with pytest.raises(ValetudoError, match="HTTP 500: boom"):
        await api.get("500")
    with pytest.raises(ValetudoError, match="HTTP 405"):
        await api.put("json")
    with pytest.raises(ValetudoAuthError):
        async for _ in api.sse("sse401"):
            pass
    with pytest.raises(ValetudoError, match="SSE sse500"):
        async for _ in api.sse("sse500"):
            pass


async def test_api_connection_refused(hass, socket_enabled) -> None:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    api = ValetudoClient(async_get_clientsession(hass), "http://127.0.0.1:9/")
    assert api.base_url == "http://127.0.0.1:9"
    with pytest.raises(ValetudoConnectionError):
        await api.get("robot")
    with pytest.raises(ValetudoConnectionError):
        async for _ in api.sse("robot/state/sse"):
            pass


# ------------------------------------------------------------------ map rendering
def test_render_roundtrip_utf8() -> None:
    png = render_map_png(MAPS["in_kitchen"])
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG"
    assert max(img.size) <= MAX_SIDE + 8 * 8
    # embedded JSON is UTF-8 (room "Küche"), parseable by the upstream extractor
    assert extract_map_from_image(png) == MAPS["in_kitchen"]


def test_render_none_and_empty() -> None:
    png = render_map_png(None)
    assert Image.open(io.BytesIO(png)).size == (1, 1)
    assert extract_map_from_image(png) is None
    empty = {"__class": "ValetudoMap", "metaData": {}, "pixelSize": 5, "layers": [], "entities": []}
    png = render_map_png(empty)
    assert extract_map_from_image(png) == empty


def test_render_all_entity_types() -> None:
    m = json.loads(json.dumps(MAPS["in_bath"]))
    m["layers"].append({"type": "wall", "pixels": [0, 0, 1, 0, 2, 0]})  # uncompressed, no dimensions
    m["layers"].append({"type": "floor", "compressedPixels": [0, 11, 20]})
    m["entities"] += [
        {"__class": "PathMapEntity", "type": "path", "points": [10, 10, 50, 10, 50, 40]},
        {"__class": "PathMapEntity", "type": "predicted_path", "points": [50, 40, 80, 40]},
        {"__class": "PolygonMapEntity", "type": "no_go_area", "points": [0, 0, 20, 0, 20, 20, 0, 20]},
        {"__class": "PolygonMapEntity", "type": "active_zone", "points": [30, 0, 40, 0, 40, 10, 30, 10]},
        {"__class": "LineMapEntity", "type": "virtual_wall", "points": [0, 30, 40, 30]},
        {"__class": "PointMapEntity", "type": "charger_location", "points": [5, 5]},
        {"__class": "PointMapEntity", "type": "go_to_target", "points": [6, 6]},
    ]
    png = render_map_png(m)
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    assert extract_map_from_image(png) == m
    # something visible was drawn
    assert img.getbbox() is not None


def test_render_neighbour_segments_get_different_colours() -> None:
    png = render_map_png(MAPS["in_kitchen"])
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    # grid: segment 1 = x 0..9, segment 2 = x 10..19, y 0..9; margin 4, scale 8
    def px(gx, gy):
        return img.getpixel(((gx + 4) * 8 + 4, (gy + 4) * 8 + 4))

    kitchen, bath = px(8, 1), px(12, 1)
    assert kitchen[3] == 255 and bath[3] == 255  # opaque floor, not the margin
    assert kitchen != bath


def test_embed_inserts_before_iend() -> None:
    png = _embed(_empty_png(), {"a": "ö"})
    assert png.endswith(b"IEND\xaeB`\x82")
    assert extract_map_from_image(png) == {"a": "ö"}


# ------------------------------------------------------------------ map utils (from upstream)
def test_extract_rejects_non_png() -> None:
    with pytest.raises(ValueError):
        extract_map_from_image(b"GIF89a....")


def test_extract_and_parse_unpacks() -> None:
    png = render_map_png(MAPS["in_kitchen"])
    data = extract_and_parse_map(png)
    seg = next(l for l in data["layers"] if l["type"] == "segment")
    assert len(seg["pixels"]) == 2 * 10 * 10
    assert extract_and_parse_map(_empty_png()) is None


def test_unpack_pixels() -> None:
    data = {"metaData": {"version": 2}, "layers": [{"compressedPixels": [3, 7, 2], "pixels": []}]}
    assert unpack_pixels(data)["layers"][0]["pixels"] == [3, 7, 4, 7]


def test_approximate_segment() -> None:
    kitchen = unpack_pixels(json.loads(json.dumps(MAPS["in_kitchen"])))
    assert approximate_segment(kitchen) == {"id": "1", "name": "Küche"}
    # robot outside every segment -> nearest one
    outside = json.loads(json.dumps(MAPS["in_bath"]))
    outside["entities"][0]["points"] = [30 * 5, 5 * 5]
    assert approximate_segment(unpack_pixels(outside)) == {"id": "2", "name": "Bad"}
    no_robot = {**kitchen, "entities": []}
    assert approximate_segment(no_robot) is None


# ------------------------------------------------------------------ coordinator helpers
def test_data_accessors() -> None:
    d = ValetudoData(
        attributes=[
            {"__class": "StatusStateAttribute", "value": "idle"},
            {"__class": "AttachmentStateAttribute", "type": "mop", "attached": True},
            {"__class": "AttachmentStateAttribute", "type": "dustbin", "attached": False},
        ]
    )
    assert d.status_value == "idle"
    assert d.attribute("AttachmentStateAttribute", "dustbin")["attached"] is False
    assert d.attribute("BatteryStateAttribute") is None
    assert len(d.attributes_of("AttachmentStateAttribute")) == 2
    assert ValetudoData().status_value is None


def test_segments_from_map() -> None:
    assert ValetudoCoordinator._segments_from_map(MAPS["in_kitchen"]) == {"1": "Küche", "2": "Bad"}
    assert ValetudoCoordinator._segments_from_map({"layers": [{"type": "wall"}]}) == {}


def _chunk(type_: bytes, data: bytes) -> bytes:
    import struct

    return struct.pack(">I", len(data)) + type_ + data + struct.pack(">I", zlib.crc32(type_ + data))


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def test_extract_malformed_pngs() -> None:

    # truncated after the signature / mid length field
    assert extract_map_from_image(PNG_SIG) is None
    assert extract_map_from_image(PNG_SIG + b"\x00\x00") is None
    # non-ASCII chunk type, zTXt without NUL separator, other keyword: all skipped
    png = PNG_SIG + _chunk(b"\xff\xfe\xfd\xfc", b"x") + _chunk(b"zTXt", b"novalue") + _chunk(b"zTXt", b"Other\x00\x00" + zlib.compress(b"{}"))
    assert extract_map_from_image(png + _chunk(b"IEND", b"")) is None
    # ValetudoMap keyword with broken compressed data or JSON raises
    with pytest.raises(ValueError, match="not readable"):
        extract_map_from_image(PNG_SIG + _chunk(b"zTXt", b"ValetudoMap\x00\x00garbage") + _chunk(b"IEND", b""))
    with pytest.raises(ValueError, match="not readable"):
        extract_map_from_image(PNG_SIG + _chunk(b"zTXt", b"ValetudoMap\x00\x00" + zlib.compress(b"{no")) + _chunk(b"IEND", b""))


def test_extract_map_size_cap(monkeypatch) -> None:
    """A crafted image must not inflate past the cap (zip bomb)."""
    monkeypatch.setattr(map_utils, "MAX_MAP_BYTES", 1000)
    bomb = zlib.compress(b"[" + b"0," * 5000 + b"0]")
    with pytest.raises(ValueError, match="larger than"):
        extract_map_from_image(PNG_SIG + _chunk(b"zTXt", b"ValetudoMap\x00\x00" + bomb) + _chunk(b"IEND", b""))


async def test_sse_event_size_cap(aiohttp_client, socket_enabled, monkeypatch) -> None:
    """A peer that never ends a line or an event is cut off instead of filling the memory."""
    monkeypatch.setattr(api_module, "MAX_SSE_EVENT_BYTES", 1000)

    async def endless_line(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        for _ in range(20):
            await resp.write(b"x" * 100)
        return resp

    async def endless_event(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        for _ in range(20):
            await resp.write(b"data: " + b"1" * 100 + b"\n")
        return resp

    app = web.Application()
    app.router.add_get("/api/v2/line", endless_line)
    app.router.add_get("/api/v2/event", endless_event)
    client = await aiohttp_client(app)
    for path in ("line", "event"):
        with pytest.raises(ValetudoError, match="larger than"):
            async for _item in _api(client).sse(path):
                pass


async def test_sse_non_json_payload(aiohttp_client, socket_enabled) -> None:
    async def handler(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b"data: {not json\n\nevent: X\ndata: [1]\n\n")
        return resp

    app = web.Application()
    app.router.add_get("/api/v2/s", handler)
    client = await aiohttp_client(app)
    got = [item async for item in _api(client).sse("s")]
    assert got == [("X", [1])]
