"""End-to-end test against the real Lumo API.

Skipped unless LUMO_API_KEY is set. It sends two small lumo-lite requests.
"""

from __future__ import annotations

import asyncio
import os
import socket
from unittest.mock import patch

import aiohttp
import pytest
import pytest_socket
from pytest_homeassistant_custom_component import plugins
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from homeassistant.components import conversation
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent, llm
from homeassistant.setup import async_setup_component

from custom_components.lumo_conversation.const import DOMAIN

API_KEY = os.environ.get("LUMO_API_KEY")

pytestmark = pytest.mark.skipif(not API_KEY, reason="LUMO_API_KEY is not set")


@pytest.fixture(autouse=True)
def allow_network():
    """Lift the network block for this module; the harness restores it per test."""
    pytest_socket.enable_socket()
    pytest_socket._remove_restrictions()  # noqa: SLF001


class _RealResolver(aiohttp.abc.AbstractResolver):
    """Resolver that goes around the DNS block of the test harness."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        infos = await asyncio.get_running_loop().run_in_executor(
            None,
            plugins._real_getaddrinfo,  # noqa: SLF001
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


async def test_live_turn_on_light(hass: HomeAssistant) -> None:
    """Lumo turns on an exposed light through the Assist API and confirms it."""
    assert await async_setup_component(hass, "light", {})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    calls = async_mock_service(hass, "light", "turn_on")

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Proton Lumo Conversation",
        data={CONF_API_KEY: API_KEY},
        options={
            CONF_LLM_HASS_API: [llm.LLM_API_ASSIST],
            "chat_model": "lumo-lite",
            "prompt": llm.DEFAULT_INSTRUCTIONS_PROMPT,
        },
    )
    entry.add_to_hass(hass)

    # The test harness blocks DNS and its shared session cannot be used here,
    # so give the integration its own session with a working resolver.
    connector = aiohttp.TCPConnector(resolver=_RealResolver())
    async with aiohttp.ClientSession(connector=connector) as session:
        with patch(
            "custom_components.lumo_conversation.async_get_clientsession", return_value=session
        ):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

        result = await conversation.async_converse(
            hass, "Turn on the kitchen light", None, Context(),
            agent_id="conversation.proton_lumo_conversation",
        )

    print("Lumo said:", result.response.speech)
    assert result.response.response_type == intent.IntentResponseType.ACTION_DONE
    assert result.response.speech["plain"]["speech"]
    assert [call.data.get("entity_id") for call in calls] == [["light.kitchen"]]
