"""Tests for the Lumo API client against a local fake server."""

from __future__ import annotations

import asyncio

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from custom_components.lumo_conversation import client as client_mod
from custom_components.lumo_conversation.client import (
    LumoApiError,
    LumoAuthError,
    LumoClient,
    LumoConnectionError,
)

pytestmark = pytest.mark.usefixtures("socket_enabled")

SSE_BODY = (
    b'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
    b"event: chat.tool_call\n"
    b'data: {"id":"t1","name":"web_search"}\r\n\r\n'
    b": keep-alive\n\n"
    b'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"stop"}],'
    b'"usage":{"prompt_tokens":1,"completion_tokens":2}}\n\n'
    b"data: [DONE]\n\n"
    b'data: {"choices":[{"delta":{"content":"ignored"}}]}\n\n'
)


async def _serve(handler):
    app = web.Application()
    app.router.add_post("/v1/chat/completions", handler)
    app.router.add_get("/v1/models", handler)
    server = TestServer(app)
    await server.start_server()
    return server


async def test_stream_parsing() -> None:
    """Chunks are parsed across arbitrary splits and extra events are skipped."""
    seen = {}

    async def handler(request: web.Request) -> web.StreamResponse:
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = await request.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        # Deliberately awkward chunk boundaries.
        for i in range(0, len(SSE_BODY), 7):
            await resp.write(SSE_BODY[i : i + 7])
        return resp

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        chunks = [c async for c in client.async_stream_chat({"model": "lumo-lite"})]
    await server.close()

    assert seen["auth"] == "Bearer pst_k"
    assert seen["body"] == {"model": "lumo-lite", "stream": True}
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["Hel", "lo"]
    assert chunks[1]["usage"]["completion_tokens"] == 2


@pytest.mark.parametrize(
    ("status", "body", "exc", "message"),
    [
        (429, {"Code": 2011, "Error": "This account has no Lumo API credit remaining", "Details": {}}, LumoApiError, "no Lumo API credit"),
        (401, {"Code": 0, "Error": "A valid Lumo API key is required", "Details": {}}, LumoAuthError, "A valid Lumo API key is required"),
        (429, {"error": {"message": "slow down"}}, LumoApiError, "slow down"),
    ],
)
async def test_errors(status, body, exc, message) -> None:
    """Error bodies in both known formats are turned into exceptions."""

    async def handler(request: web.Request) -> web.Response:
        return web.json_response(body, status=status)

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(exc, match=message):
            await client.async_validate_key()
        with pytest.raises(exc, match=message):
            async for _ in client.async_stream_chat({"model": "lumo-lite"}):
                pass
    await server.close()


async def test_list_models() -> None:
    """Archived and non-chat models are left out."""

    async def handler(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "data": [
                    {"id": "lumo-lite", "archived": False, "capabilities": {"completion_chat": True}},
                    {"id": "old", "archived": True, "capabilities": {"completion_chat": True}},
                    {"id": "embed", "archived": False, "capabilities": {"completion_chat": False}},
                ]
            }
        )

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        models = await client.async_list_models()
    await server.close()

    assert [m["id"] for m in models] == ["lumo-lite"]


async def test_validate_key_uses_models_endpoint() -> None:
    """The key check is one GET to the models endpoint and nothing else."""
    requests = []

    async def handler(request: web.Request) -> web.Response:
        requests.append((request.method, request.path, request.headers["Authorization"]))
        return web.json_response({"data": []})

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        await LumoClient(session, "pst_k", str(server.make_url("/v1"))).async_validate_key()
    await server.close()

    assert requests == [("GET", "/v1/models", "Bearer pst_k")]


async def test_validate_key_refuses_unprefixed_key() -> None:
    """A key without the prefix is refused without any request.

    The models endpoint would answer such a key as an anonymous request.
    """
    requests = []

    async def handler(request: web.Request) -> web.Response:
        requests.append(request.path)
        return web.json_response({"data": []})

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        with pytest.raises(LumoAuthError):
            await LumoClient(session, "k", str(server.make_url("/v1"))).async_validate_key()
    await server.close()

    assert requests == []


@pytest.mark.parametrize(
    ("sse_error", "expected_msg", "expected_code"),
    [
        (b'data: {"error":{"message":"stream boom"}}\n\n', "stream boom", None),
        (b'data: {"Code":2011,"Error":"no credit","Details":{}}\n\n', "no credit", 2011),
    ],
)
async def test_mid_stream_sse_error(sse_error, expected_msg, expected_code) -> None:
    """An error event arriving mid-stream raises LumoApiError."""

    async def handler(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n')
        await resp.write(sse_error)
        return resp

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        received = []
        with pytest.raises(LumoApiError, match=expected_msg) as exc_info:
            async for chunk in client.async_stream_chat({"model": "lumo-lite"}):
                received.append(chunk)
    await server.close()

    assert len(received) == 1
    assert exc_info.value.code == expected_code


async def test_oversized_sse_line_raises(monkeypatch) -> None:
    """A single SSE line exceeding MAX_SSE_EVENT_BYTES aborts with LumoApiError."""
    monkeypatch.setattr(client_mod, "MAX_SSE_EVENT_BYTES", 128)

    async def handler(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b"data: " + b"x" * 256 + b"\n\n")
        return resp

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoApiError, match="exceeded size limit"):
            async for _ in client.async_stream_chat({"model": "lumo-lite"}):
                pass
    await server.close()


async def test_oversized_multiline_sse_event_raises(monkeypatch) -> None:
    """Multiple data lines in one SSE event exceeding MAX_SSE_EVENT_BYTES abort."""
    monkeypatch.setattr(client_mod, "MAX_SSE_EVENT_BYTES", 128)

    async def handler(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        for _ in range(10):
            await resp.write(b"data: " + b"a" * 20 + b"\n")
        await resp.write(b"\n")
        return resp

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoApiError, match="exceeded size limit"):
            async for _ in client.async_stream_chat({"model": "lumo-lite"}):
                pass
    await server.close()


async def test_oversized_error_body_is_capped(monkeypatch) -> None:
    """An oversized error response body is bounded before decoding."""
    monkeypatch.setattr(client_mod, "MAX_ERROR_BODY_BYTES", 64)

    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=500, text="E" * 1024)

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoApiError) as exc_info:
            await client.async_list_models()
    await server.close()

    assert exc_info.value.status == 500
    assert str(exc_info.value) == "E" * 64


async def test_error_body_invalid_charset_falls_back_to_utf8() -> None:
    """A bogus charset header on an error response does not raise LookupError."""

    async def handler(request: web.Request) -> web.Response:
        return web.Response(
            status=502,
            body=b"bad gateway",
            headers={"Content-Type": "text/plain; charset=not-a-real-charset"},
        )

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoApiError, match="bad gateway") as exc_info:
            await client.async_list_models()
    await server.close()

    assert exc_info.value.status == 502


@pytest.mark.parametrize("payload", [{"data": 123}, 42, "not-a-list"])
async def test_list_models_invalid_payload_raises_api_error(payload) -> None:
    """A non-list /models JSON payload raises LumoApiError instead of TypeError."""

    async def handler(request: web.Request) -> web.Response:
        return web.json_response(payload)

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoApiError, match="Invalid response"):
            await client.async_list_models()
    await server.close()


async def test_list_models_cache_hit_and_ttl_expiry(monkeypatch) -> None:
    """Cached model list is reused within TTL and refreshed after expiry."""
    now = 1000.0
    monkeypatch.setattr(client_mod.time, "monotonic", lambda: now)

    calls = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal calls
        calls += 1
        return web.json_response({"data": [{"id": f"lumo-{calls}"}]})

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        first = await client.async_list_models(use_cache=True)
        first.append({"id": "mutated"})
        second = await client.async_list_models(use_cache=True)

        now += client_mod.MODELS_CACHE_TTL + 1
        third = await client.async_list_models(use_cache=True)
    await server.close()

    assert calls == 2
    assert [m["id"] for m in second] == ["lumo-1"]
    assert [m["id"] for m in third] == ["lumo-2"]


async def test_validate_key_bypasses_models_cache() -> None:
    """Key validation always queries the server even with a warm model cache."""
    calls = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return web.json_response({"data": [{"id": "lumo-lite"}]})
        return web.json_response({"Code": 0, "Error": "revoked"}, status=401)

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        assert [m["id"] for m in await client.async_list_models(use_cache=True)] == [
            "lumo-lite"
        ]
        with pytest.raises(LumoAuthError, match="revoked"):
            await client.async_validate_key()
    await server.close()

    assert calls == 2


async def test_list_models_respects_custom_timeout() -> None:
    """A short timeout aborts a slow models request with LumoConnectionError."""

    async def handler(request: web.Request) -> web.Response:
        await asyncio.sleep(0.2)
        return web.json_response({"data": [{"id": "lumo-lite"}]})

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
        with pytest.raises(LumoConnectionError):
            await client.async_list_models(use_cache=True, timeout=0.05)
    await server.close()
