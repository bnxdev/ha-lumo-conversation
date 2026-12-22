"""Fixtures for the Proton Lumo tests."""

from __future__ import annotations

import copy
import inspect
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.lumo_conversation.const import DOMAIN
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.helpers import chat_session, llm
from homeassistant.setup import async_setup_component

from .common import MockConfigEntry


@pytest.fixture(autouse=True)
async def base_setup(hass: HomeAssistant, enable_custom_integrations) -> None:
    """Allow custom integrations and set up what the conversation component needs."""
    assert await async_setup_component(hass, "homeassistant", {})


class FakeStream:
    """Stand-in for LumoClient.async_stream_chat that replays scripted chunks."""

    def __init__(self) -> None:
        """Initialize the fake."""
        self.responses: list[list[dict[str, Any]] | Exception] = []
        self.payloads: list[dict[str, Any]] = []

    def __call__(self, payload: dict[str, Any]):
        """Record the payload and return the next scripted response."""
        self.payloads.append(copy.deepcopy(payload))
        response = self.responses.pop(0)

        async def _gen():
            if isinstance(response, Exception):
                raise response
            for chunk in response:
                yield chunk

        return _gen()


@pytest.fixture
def fake_stream():
    """Patch the streaming call of the client."""
    fake = FakeStream()
    with patch(
        "custom_components.lumo_conversation.client.LumoClient.async_stream_chat",
        side_effect=fake,
    ):
        yield fake


@pytest.fixture
async def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Set up the integration with the Assist API enabled."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Proton Lumo Conversation",
        data={CONF_API_KEY: "test-key"},
        options={CONF_LLM_HASS_API: [llm.LLM_API_ASSIST], "chat_model": "lumo-lite"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def text_chunk(text: str, finish: str | None = None) -> dict[str, Any]:
    """Build a streamed text chunk."""
    return {
        "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]
    }


def open_chat_session(hass: HomeAssistant):
    """Open a chat session that belongs to no user, for a test that fills the log.

    Home Assistant 2026.12 asks which user a session is for. 2026.10 and older
    do not take the answer.
    """
    if "context" in inspect.signature(chat_session.async_get_chat_session).parameters:
        return chat_session.async_get_chat_session(hass, context=None)
    return chat_session.async_get_chat_session(hass)
