"""Tests for the diagnostics download."""

from __future__ import annotations

from datetime import timedelta
import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumo_conversation.const import CONF_EXPIRES, DOMAIN
from custom_components.lumo_conversation.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util


async def test_diagnostics_leave_out_what_is_private(hass: HomeAssistant) -> None:
    """The settings are given, without the API key or the user's instructions."""
    expires = (dt_util.now().date() + timedelta(days=2)).isoformat()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Lumo",
        data={CONF_API_KEY: "pst_secret", CONF_EXPIRES: expires},
        options={
            "chat_model": "lumo-max",
            "prompt": "My name is Alex and I live at number 4.",
            CONF_LLM_HASS_API: ["assist"],
            "web_search": True,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result == {
        "entry": {
            "version": 1,
            "state": "loaded",
            "data": {CONF_API_KEY: "**REDACTED**", CONF_EXPIRES: expires},
            "options": {
                "chat_model": "lumo-max",
                "prompt": "custom, 39 characters",
                CONF_LLM_HASS_API: ["assist"],
                "web_search": True,
            },
        },
        "expiry_issues": ["key_expiring_soon"],
    }
    # It is saved as a JSON file, and nothing private is anywhere in it.
    text = json.dumps(result)
    assert "pst_secret" not in text
    assert "Alex" not in text


async def test_diagnostics_default_instructions(hass: HomeAssistant) -> None:
    """Instructions left at Home Assistant's default are reported as such."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "pst_secret"},
        options={"prompt": llm.DEFAULT_INSTRUCTIONS_PROMPT},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"]["options"] == {"prompt": "default"}
    assert result["expiry_issues"] == []
