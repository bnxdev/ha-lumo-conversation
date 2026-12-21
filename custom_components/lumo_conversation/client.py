"""Minimal async client for the Proton Lumo API.

The Lumo API follows the OpenAI chat completions schema, so only the two
endpoints the integration needs are implemented here. It has no dependency on
Home Assistant, which keeps it easy to test on its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import json
import time
from typing import Any

import aiohttp

from .const import BASE_URL, LOGGER

CONNECT_TIMEOUT = 10
# Shorter timeout when fetching the model list for the options UI.
OPTIONS_MODELS_TIMEOUT = 4
# How long to reuse a fetched model list before refreshing it.
MODELS_CACHE_TTL = 15 * 60
# Longest silence tolerated between two chunks of a response.
READ_TIMEOUT = 120

# A chat request that fails before any of the answer arrived is sent once
# more after a short pause, when the failure is likely to be momentary: the
# connection failed, or the server answered with one of these statuses.
# Timeouts are not retried, they have already taken long enough.
STREAM_ATTEMPTS = 2
RETRY_DELAY = 1.0
RETRY_STATUSES = frozenset({429, 502, 503, 504})

# Bounds on response reading to protect against misbehaving servers.
MAX_ERROR_BODY_BYTES = 64 * 1024
MAX_SSE_EVENT_BYTES = 2 * 1024 * 1024

# Every Lumo API key starts with this.
API_KEY_PREFIX = "pst_"


class LumoError(Exception):
    """Base error for the Lumo API."""


class LumoConnectionError(LumoError):
    """The API could not be reached."""


class LumoTimeoutError(LumoConnectionError):
    """The API did not connect or answer in time."""


class LumoAuthError(LumoError):
    """The API key was rejected."""


class LumoApiError(LumoError):
    """The API returned an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error with the HTTP status, if there was one."""
        super().__init__(message)
        self.status = status


def _error_message(body: str, status: int | None) -> str:
    """Extract a readable message from an error body."""
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if isinstance(data, dict):
        # Proton style: {"Code": 0, "Error": "...", "Details": {}}
        proton_error = data.get("Error")
        if isinstance(proton_error, str):
            return proton_error
        # OpenAI style: {"error": {"message": "..."}}
        error = data.get("error")
        if isinstance(error, dict):
            error = error.get("message")
        if isinstance(error, str):
            return error
        message = data.get("message")
        if isinstance(message, str):
            return message
    return body.strip()[:200] or (f"HTTP {status}" if status else "Unknown error")


def _is_momentary(err: LumoError) -> bool:
    """Tell whether sending the same request again may well succeed."""
    if isinstance(err, LumoTimeoutError):
        return False
    if isinstance(err, LumoConnectionError):
        return True
    return isinstance(err, LumoApiError) and err.status in RETRY_STATUSES


def _error_from_body(body: str, status: int | None) -> LumoError:
    """Build the error that an error body stands for.

    Only 401 is taken to mean the key. The API's errors are not documented,
    so every other error keeps the message the API gave rather than being
    given a meaning here. ``status`` is None for an error sent inside a
    response stream.
    """
    message = _error_message(body, status)
    if status == 401:
        return LumoAuthError(message)
    return LumoApiError(message, status)


async def _read_bounded(resp: aiohttp.ClientResponse, limit: int) -> bytes:
    """Read at most ``limit`` bytes from a response body."""
    chunks: list[bytes] = []
    remaining = limit
    while remaining > 0:
        chunk = await resp.content.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


async def _raise_for_status(resp: aiohttp.ClientResponse) -> None:
    """Raise the matching LumoError for an unsuccessful response."""
    if resp.status < 400:
        return
    raw_body = await _read_bounded(resp, MAX_ERROR_BODY_BYTES)
    try:
        body = raw_body.decode(resp.charset or "utf-8", errors="replace")
    except LookupError:
        body = raw_body.decode("utf-8", errors="replace")
    raise _error_from_body(body, resp.status)


class LumoClient:
    """Client for the Proton Lumo API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        base_url: str = BASE_URL,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._models_cache: tuple[float, list[dict[str, Any]]] | None = None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    async def async_list_models(
        self,
        *,
        use_cache: bool = False,
        timeout: float = CONNECT_TIMEOUT,
    ) -> list[dict[str, Any]]:
        """Return the models that can be used for chat, skipping archived ones."""
        if use_cache and self._models_cache is not None:
            cached_at, cached_models = self._models_cache
            if time.monotonic() - cached_at < MODELS_CACHE_TTL:
                return list(cached_models)

        try:
            async with self._session.get(
                f"{self._base_url}/models",
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                await _raise_for_status(resp)
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise LumoConnectionError(str(err) or type(err).__name__) from err
        except ValueError as err:
            raise LumoApiError("Invalid response from the Lumo API") from err

        models = data.get("data", []) if isinstance(data, dict) else data
        if not isinstance(models, list):
            raise LumoApiError("Invalid response from the Lumo API")
        result = [
            model
            for model in models
            if isinstance(model, dict)
            and model.get("id")
            and not model.get("archived")
            and (model.get("capabilities") or {}).get("completion_chat", True)
        ]
        if result:
            self._models_cache = (time.monotonic(), result)
        return list(result)

    async def async_validate_key(self) -> None:
        """Check the API key with the models endpoint, which is free of charge.

        The endpoint rejects a wrong key with 401, but only when the key has
        the usual prefix: anything else is treated as an anonymous request and
        answered normally. Such keys are refused here, as the chat endpoint
        would refuse them.
        """
        if not self._api_key.startswith(API_KEY_PREFIX):
            raise LumoAuthError("A valid Lumo API key is required")
        await self.async_list_models(use_cache=False, timeout=CONNECT_TIMEOUT)

    async def async_stream_chat(
        self, payload: dict[str, Any]
    ) -> AsyncGenerator[dict[str, Any]]:
        """Send a chat completion request and yield the streamed chunks.

        Only OpenAI style chunks (objects with ``choices`` or ``usage``) are
        yielded. Lumo specific events, such as the progress of server-side
        tools, are skipped.

        A request that fails for a momentary reason is sent again, but only
        as long as no chunk was yielded: after that the caller has part of
        the answer, and a second request would repeat it.
        """
        for attempt in range(1, STREAM_ATTEMPTS + 1):
            started = False
            try:
                async for chunk in self._async_stream_chat_once(payload):
                    started = True
                    yield chunk
            except LumoError as err:
                if started or attempt == STREAM_ATTEMPTS or not _is_momentary(err):
                    raise
                LOGGER.debug(
                    "Lumo API request failed (%s), trying again in %s s",
                    err,
                    RETRY_DELAY,
                )
                await asyncio.sleep(RETRY_DELAY)
            else:
                return

    async def _async_stream_chat_once(
        self, payload: dict[str, Any]
    ) -> AsyncGenerator[dict[str, Any]]:
        """Send a chat completion request once and yield the streamed chunks."""
        try:
            async with self._session.post(
                f"{self._base_url}/chat/completions",
                headers={**self._headers, "Accept": "text/event-stream"},
                json={**payload, "stream": True},
                timeout=aiohttp.ClientTimeout(
                    total=None, sock_connect=CONNECT_TIMEOUT, sock_read=READ_TIMEOUT
                ),
            ) as resp:
                await _raise_for_status(resp)
                async for data in _iter_sse_data(resp):
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if "choices" not in chunk and (
                        "error" in chunk or "Error" in chunk
                    ):
                        raise _error_from_body(data, None)
                    if "choices" in chunk or "usage" in chunk:
                        yield chunk
        except TimeoutError as err:
            raise LumoTimeoutError(str(err) or type(err).__name__) from err
        except aiohttp.ClientError as err:
            raise LumoConnectionError(str(err) or type(err).__name__) from err


async def _iter_sse_data(resp: aiohttp.ClientResponse) -> AsyncGenerator[str]:
    """Yield the data payload of each server-sent event.

    The body is split by hand instead of with ``readline`` because a single
    event can be larger than aiohttp's line limit, while still capping
    line and event sizes to bound memory use.
    """
    buffer = bytearray()
    start = 0
    data_lines: list[str] = []
    event_bytes = 0
    async for part in resp.content.iter_any():
        buffer.extend(part)
        while (pos := buffer.find(b"\n", start)) != -1:
            if pos - start > MAX_SSE_EVENT_BYTES:
                raise LumoApiError("Lumo API event exceeded size limit")
            raw_line = bytes(buffer[start:pos]).rstrip(b"\r")
            start = pos + 1
            line = raw_line.decode("utf-8", errors="replace")
            if not line:
                if data_lines:
                    yield "\n".join(data_lines)
                    data_lines = []
                    event_bytes = 0
            elif line.startswith("data:"):
                event_bytes += len(raw_line)
                if event_bytes > MAX_SSE_EVENT_BYTES:
                    raise LumoApiError("Lumo API event exceeded size limit")
                data_lines.append(line[5:].removeprefix(" "))
            # "event:", "id:", "retry:" and comment lines are ignored.
        if start == len(buffer):
            buffer.clear()
            start = 0
        elif start > 0:
            del buffer[:start]
            start = 0
        if len(buffer) > MAX_SSE_EVENT_BYTES:
            raise LumoApiError("Lumo API event exceeded size limit")
    if buffer:
        raw_tail = bytes(buffer).rstrip(b"\r")
        tail = raw_tail.decode("utf-8", errors="replace")
        if tail.startswith("data:"):
            event_bytes += len(raw_tail)
            if event_bytes > MAX_SSE_EVENT_BYTES:
                raise LumoApiError("Lumo API event exceeded size limit")
            data_lines.append(tail[5:].removeprefix(" "))
    if data_lines:
        yield "\n".join(data_lines)
