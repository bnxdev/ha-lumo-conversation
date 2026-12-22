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
    LumoTimeoutError,
)

pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait before a request is sent again."""
    monkeypatch.setattr(client_mod, "RETRY_DELAY", 0)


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
        (
            401,
            {"Code": 0, "Error": "Invalid or expired API key", "Details": {}},
            LumoAuthError,
            "Invalid or expired API key",
        ),
        # Only 401 means the key: anything else keeps the reason the API gave.
        (
            403,
            {
                "Code": 0,
                "Error": "Your plan does not include API access",
                "Details": {},
            },
            LumoApiError,
            "does not include API access",
        ),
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
                    {
                        "id": "lumo-lite",
                        "archived": False,
                        "capabilities": {"completion_chat": True},
                    },
                    {
                        "id": "old",
                        "archived": True,
                        "capabilities": {"completion_chat": True},
                    },
                    {
                        "id": "embed",
                        "archived": False,
                        "capabilities": {"completion_chat": False},
                    },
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
        requests.append(
            (request.method, request.path, request.headers["Authorization"])
        )
        return web.json_response({"data": []})

    server = await _serve(handler)
    async with aiohttp.ClientSession() as session:
        await LumoClient(
            session, "pst_k", str(server.make_url("/v1"))
        ).async_validate_key()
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
            await LumoClient(
                session, "k", str(server.make_url("/v1"))
            ).async_validate_key()
    await server.close()

    assert requests == []


@pytest.mark.parametrize(
    ("sse_error", "expected_msg"),
    [
        (b'data: {"error":{"message":"stream boom"}}\n\n', "stream boom"),
        (b'data: {"Code":0,"Error":"refused","Details":{}}\n\n', "refused"),
    ],
)
async def test_mid_stream_sse_error(sse_error, expected_msg) -> None:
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
        with pytest.raises(LumoApiError, match=expected_msg):
            async for chunk in client.async_stream_chat({"model": "lumo-lite"}):
                received.append(chunk)
    await server.close()

    assert len(received) == 1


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


def _scripted(responses: list):
    """Build a chat handler that plays one scripted response for each request.

    A response is an HTTP status, "ok" for a short answer, "drop" to close the
    connection without answering, or "cut" to close it after the first chunk.
    """
    requests: list[str] = []

    async def handler(request: web.Request) -> web.StreamResponse:
        requests.append(request.path)
        response = responses.pop(0)
        if isinstance(response, int):
            return web.json_response({"Code": 0, "Error": "busy"}, status=response)
        if response == "drop":
            request.transport.close()
            return web.Response()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n')
        if response == "cut":
            await resp.write(b'data: {"error":{"message":"cut off"}}\n\n')
        else:
            await resp.write(b"data: [DONE]\n\n")
        return resp

    return handler, requests


async def _chat(handler) -> list[dict]:
    """Run one chat request against the handler and return its chunks."""
    server = await _serve(handler)
    try:
        async with aiohttp.ClientSession() as session:
            client = LumoClient(session, "pst_k", str(server.make_url("/v1")))
            return [c async for c in client.async_stream_chat({"model": "lumo-lite"})]
    finally:
        await server.close()


@pytest.mark.parametrize("first", [429, 502, 503, 504, "drop"])
async def test_momentary_failure_is_retried_once(first) -> None:
    """A failure that may pass is followed by a second request, which answers."""
    handler, requests = _scripted([first, "ok"])

    chunks = await _chat(handler)

    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["Hi"]
    assert len(requests) == 2


async def test_retry_gives_up_after_second_failure() -> None:
    """The error of the second attempt is raised, and no third request is made."""
    handler, requests = _scripted([503, 502, "ok"])

    with pytest.raises(LumoApiError) as exc_info:
        await _chat(handler)

    assert exc_info.value.status == 502
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("status", "exc"), [(400, LumoApiError), (401, LumoAuthError), (500, LumoApiError)]
)
async def test_other_errors_are_not_retried(status, exc) -> None:
    """An error that a second request would only repeat is raised at once."""
    handler, requests = _scripted([status, "ok"])

    with pytest.raises(exc):
        await _chat(handler)

    assert len(requests) == 1


async def test_failure_after_first_chunk_is_not_retried() -> None:
    """Once part of the answer was passed on, the request is not sent again."""
    handler, requests = _scripted(["cut", "ok"])

    with pytest.raises(LumoApiError, match="cut off"):
        await _chat(handler)

    assert len(requests) == 1


async def test_timeout_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request that timed out has taken long enough already."""
    monkeypatch.setattr(client_mod, "READ_TIMEOUT", 0.05)
    requests = []

    async def handler(request: web.Request) -> web.StreamResponse:
        requests.append(request.path)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await asyncio.sleep(1)
        return resp

    with pytest.raises(LumoTimeoutError):
        await _chat(handler)

    assert len(requests) == 1


async def test_stream_without_final_newline() -> None:
    """The last event is still read when the stream ends without a newline."""

    async def handler(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(
            b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":"!"}}]}'
        )
        return resp

    chunks = await _chat(handler)

    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["Hi", "!"]


async def test_unusable_events_are_skipped() -> None:
    """Data that is not JSON, not an object or not a chunk is passed over."""

    async def handler(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(
            b"data: not json\n\n"
            b"data: 42\n\n"
            b'data: {"something":"else"}\n\n'
            b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return resp

    chunks = await _chat(handler)

    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["Hi"]
