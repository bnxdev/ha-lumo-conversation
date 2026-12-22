"""Tests against the real Lumo API.

Skipped unless LUMO_API_KEY is set. They check what the integration assumes
about the API, to notice when Lumo changes it: the model list, how a bad key
is refused, and the shape of streamed answers, reasoning and tool calls. A full
run sends five small lumo-lite requests.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import json
import os
import socket
from unittest.mock import patch

import aiohttp
import pytest
import pytest_socket

from custom_components.lumo_conversation.client import (
    API_KEY_PREFIX,
    LumoAuthError,
    LumoClient,
)
from custom_components.lumo_conversation.const import DEFAULT_CHAT_MODEL, DOMAIN
from homeassistant.components import conversation
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry as er, intent, llm
from homeassistant.setup import async_setup_component

from .common import MockConfigEntry, async_mock_service, plugins

API_KEY = os.environ.get("LUMO_API_KEY")

pytestmark = pytest.mark.skipif(not API_KEY, reason="LUMO_API_KEY is not set")


@pytest.fixture(autouse=True)
def allow_network():
    """Lift the network block for this module; the harness restores it per test."""
    pytest_socket.enable_socket()
    pytest_socket._remove_restrictions()


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Tolerate the timer a closing TLS connection leaves behind.

    After the session is closed, asyncio waits a while for the server to
    confirm the TLS shutdown. The harness fails a test on any timer left over,
    unless this says they are expected.
    """
    return True


class _RealResolver(aiohttp.abc.AbstractResolver):
    """Resolver that goes around the DNS block of the test harness."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        infos = await asyncio.get_running_loop().run_in_executor(
            None,
            plugins._real_getaddrinfo,
            host,
            port,
            family,
            socket.SOCK_STREAM,
        )
        return [
            {
                "hostname": host,
                "host": info[4][0],
                "port": info[4][1],
                "family": info[0],
                "proto": info[2],
                "flags": socket.AI_NUMERICHOST,
            }
            for info in infos
        ]

    async def close(self) -> None:
        """Nothing to release."""


@pytest.fixture
async def session() -> AsyncGenerator[aiohttp.ClientSession]:
    """Session that can reach the internet.

    The test harness blocks DNS and its shared session cannot be used here.
    """
    connector = aiohttp.TCPConnector(resolver=_RealResolver())
    async with aiohttp.ClientSession(connector=connector) as session:
        yield session


def _user(text: str) -> dict:
    return {
        "model": DEFAULT_CHAT_MODEL,
        "messages": [{"role": "user", "content": text}],
    }


async def test_live_models(session: aiohttp.ClientSession) -> None:
    """The model list has at least one usable model, each with a text id."""
    models = await LumoClient(session, API_KEY).async_list_models()

    print("Lumo models:", [model["id"] for model in models])
    assert models
    assert all(isinstance(model["id"], str) for model in models)


async def test_live_default_model_offered(session: aiohttp.ClientSession) -> None:
    """The model used when none is chosen still exists."""
    models = await LumoClient(session, API_KEY).async_list_models()

    assert DEFAULT_CHAT_MODEL in [model["id"] for model in models]


async def test_live_key_is_valid(session: aiohttp.ClientSession) -> None:
    """The key check of the config flow accepts a working key."""
    assert API_KEY.startswith(API_KEY_PREFIX)
    await LumoClient(session, API_KEY).async_validate_key()


async def test_live_wrong_key_rejected(session: aiohttp.ClientSession) -> None:
    """A wrong key is refused as an auth error, by the key check and by chat.

    The second is what starts the reauthentication flow.
    """
    # Shaped like a real key: the model list only refuses those, and answers
    # anything else as an anonymous request.
    client = LumoClient(session, API_KEY_PREFIX + "0123456789abcdef" * 4)

    with pytest.raises(LumoAuthError):
        await client.async_validate_key()
    with pytest.raises(LumoAuthError):
        async for _chunk in client.async_stream_chat(_user("Hello")):
            pass


async def test_live_chat_completion(session: aiohttp.ClientSession) -> None:
    """A chat request is answered with a stream of OpenAI style text deltas."""
    client = LumoClient(session, API_KEY)

    chunks = [
        chunk
        async for chunk in client.async_stream_chat(
            _user("Reply with the single word: pong")
        )
    ]

    deltas = [
        chunk["choices"][0].get("delta") or {}
        for chunk in chunks
        if chunk.get("choices")
    ]
    assert deltas, f"no chunk with choices in {chunks}"
    # The integration reads the text as a string, or as a list of text parts.
    contents = [d["content"] for d in deltas if d.get("content")]
    assert all(isinstance(content, (str, list)) for content in contents)
    text = "".join(
        content
        if isinstance(content, str)
        else "".join(part.get("text", "") for part in content)
        for content in contents
    )
    print("Lumo said:", text)
    assert "pong" in text.lower()
    # Token counts are optional, but must keep their names when sent.
    for chunk in chunks:
        if usage := chunk.get("usage"):
            assert isinstance(usage.get("prompt_tokens"), int)
            assert isinstance(usage.get("completion_tokens"), int)


async def test_live_reasoning(session: aiohttp.ClientSession) -> None:
    """The reasoning of a model is streamed in delta.reasoning.

    The API documentation does not name the field, so this is what tells when
    it changes. Lumo does not reason every time it is allowed to, so no
    reasoning is expected here, only its field: the deltas have it either
    way, as null while there is none.
    """
    client = LumoClient(session, API_KEY)
    payload = {
        **_user("What is 17 times 23? Answer with the number only."),
        "reasoning_effort": "medium",
    }

    deltas = [
        choice.get("delta") or {}
        async for chunk in client.async_stream_chat(payload)
        for choice in chunk.get("choices") or []
    ]

    assert any("reasoning" in delta for delta in deltas), (
        f"no reasoning field in the delta keys {sorted(set().union(*deltas))}"
    )
    # The integration reads it as it reads the answer: a string, or a list of
    # text parts.
    reasoning = [d["reasoning"] for d in deltas if d.get("reasoning") is not None]
    assert all(isinstance(part, (str, list)) for part in reasoning)
    print("Lumo reasoned:", reasoning or "not this time")
    # An answer comes with or without reasoning.
    assert any(d.get("content") for d in deltas)


async def test_live_tool_call(session: aiohttp.ClientSession) -> None:
    """A function offered as a tool is called with JSON arguments."""
    client = LumoClient(session, API_KEY)
    payload = {
        **_user("What is the weather in Edinburgh right now? Use the tool."),
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get the current weather of a city.",
                    "parameters": {
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                        "required": ["city"],
                    },
                },
            }
        ],
    }

    parts = [
        part
        async for chunk in client.async_stream_chat(payload)
        for choice in chunk.get("choices") or []
        for part in (choice.get("delta") or {}).get("tool_calls") or []
    ]

    assert parts, "Lumo did not call the tool"
    functions = [part.get("function") or {} for part in parts]
    names = {function["name"] for function in functions if function.get("name")}
    assert names == {"get_weather"}
    # The arguments are a JSON string, which may be split over several chunks.
    arguments = json.loads("".join(f.get("arguments") or "" for f in functions))
    print("Lumo called get_weather with:", arguments)
    assert "edinburgh" in arguments["city"].lower()


async def test_live_turn_on_light(
    hass: HomeAssistant, session: aiohttp.ClientSession
) -> None:
    """Lumo turns on an exposed light through the Assist API and confirms it."""
    assert await async_setup_component(hass, "light", {})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    calls = async_mock_service(hass, "light", "turn_on")

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Lumo",
        data={CONF_API_KEY: API_KEY},
        options={
            CONF_LLM_HASS_API: [llm.LLM_API_ASSIST],
            "chat_model": "lumo-lite",
            "prompt": llm.DEFAULT_INSTRUCTIONS_PROMPT,
        },
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.lumo_conversation.async_get_clientsession",
        return_value=session,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    # The entity id comes from the entry title, so it is looked up.
    [agent_id] = [
        entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    ]
    result = await conversation.async_converse(
        hass,
        "Turn on the kitchen light",
        None,
        Context(),
        agent_id=agent_id,
    )

    print("Lumo said:", result.response.speech)
    assert result.response.response_type == intent.IntentResponseType.ACTION_DONE
    assert result.response.speech["plain"]["speech"]
    assert [call.data.get("entity_id") for call in calls] == [["light.kitchen"]]
