"""Tests for the Lumo config and options flows."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumo_conversation.client import (
    OPTIONS_MODELS_TIMEOUT,
    LumoApiError,
    LumoAuthError,
    LumoConnectionError,
)
from custom_components.lumo_conversation.config_flow import LumoOptionsFlow
from custom_components.lumo_conversation.const import CONF_MAX_TOKENS, DOMAIN

VALIDATE = "custom_components.lumo_conversation.client.LumoClient.async_validate_key"
LIST_MODELS = "custom_components.lumo_conversation.client.LumoClient.async_list_models"


async def test_user_flow(hass: HomeAssistant) -> None:
    """A working key creates the entry with default options."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    with patch(VALIDATE), patch(
        "custom_components.lumo_conversation.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: " key "}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_API_KEY: "key"}
    assert result["options"]["chat_model"] == "lumo-lite"
    assert result["options"][CONF_LLM_HASS_API] == ["assist"]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (LumoAuthError("x"), "invalid_auth"),
        (LumoConnectionError("x"), "cannot_connect"),
        (LumoApiError("x", 429), "rate_limited"),
        (LumoApiError("x", 500), "api_error"),
    ],
)
async def test_user_flow_errors(hass: HomeAssistant, error, expected) -> None:
    """Each failure shows its own message and the form stays open."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with patch(VALIDATE, side_effect=error):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "key"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


async def test_reauth(hass: HomeAssistant, config_entry) -> None:
    """Reauthentication replaces the stored key."""
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    with patch(VALIDATE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "new-key"}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_KEY] == "new-key"


async def test_options_flow(hass: HomeAssistant, config_entry) -> None:
    """Options are saved, and clearing the API list makes the agent chat only."""
    models = [{"id": "lumo-lite", "name": "Lumo Lite"}, {"id": "apertus-15"}]
    with patch(LIST_MODELS, return_value=models):
        result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "chat_model": "apertus-15",
            "prompt": "Be brief.",
            CONF_LLM_HASS_API: [],
            "reasoning_effort": "medium",
            "web_search": True,
            "max_tokens": 200.0,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {
        "chat_model": "apertus-15",
        "prompt": "Be brief.",
        "reasoning_effort": "medium",
        "web_search": True,
        "max_tokens": 200,
    }
    device_registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(device_registry, config_entry.entry_id)
    assert len(devices) == 1
    assert devices[0].model == "apertus-15"


async def test_options_flow_without_model_list(hass: HomeAssistant, config_entry) -> None:
    """The form still opens when the model list cannot be fetched."""
    with patch(LIST_MODELS, side_effect=LumoConnectionError("down")) as mock_list:
        result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    mock_list.assert_called_once_with(use_cache=True, timeout=OPTIONS_MODELS_TIMEOUT)


async def test_options_flow_clear_max_tokens(hass: HomeAssistant, config_entry) -> None:
    """Clearing max_tokens removes it from options instead of failing."""
    hass.config_entries.async_update_entry(
        config_entry,
        options={**config_entry.options, CONF_MAX_TOKENS: 250},
    )
    await hass.async_block_till_done()

    with patch(LIST_MODELS, return_value=[{"id": "lumo-lite"}]):
        result = await hass.config_entries.options.async_init(config_entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "chat_model": "lumo-lite",
            "reasoning_effort": "none",
            "web_search": False,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_MAX_TOKENS not in config_entry.options


async def test_options_flow_none_max_tokens_does_not_raise(
    hass: HomeAssistant, config_entry
) -> None:
    """Passing max_tokens=None directly to async_step_init drops the key cleanly."""
    flow = LumoOptionsFlow()
    flow.hass = hass
    result = await flow.async_step_init(
        {
            "chat_model": "lumo-lite",
            "reasoning_effort": "none",
            "web_search": False,
            CONF_MAX_TOKENS: None,
        }
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_MAX_TOKENS not in result["data"]


async def test_reconfigure_flow(
    hass: HomeAssistant, config_entry, caplog: pytest.LogCaptureFixture
) -> None:
    """Reconfigure updates the stored API key proactively without deprecation warnings."""
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch(VALIDATE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: " pst_rotated "}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_API_KEY] == "pst_rotated"
    assert "update listener" not in caplog.text


async def test_reconfigure_flow_errors(hass: HomeAssistant, config_entry) -> None:
    """Reconfigure shows validation errors and stays on the form."""
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(VALIDATE, side_effect=LumoAuthError("bad")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "pst_bad"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": "invalid_auth"}


async def test_reconfigure_flow_duplicate_key_aborts(
    hass: HomeAssistant, config_entry
) -> None:
    """Reconfigure aborts if the new key already belongs to another entry."""
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other Lumo",
        data={CONF_API_KEY: "pst_other"},
    )
    other.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": config_entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "pst_other"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
