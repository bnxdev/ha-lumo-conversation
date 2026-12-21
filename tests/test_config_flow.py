"""Tests for the Lumo config and options flows."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumo_conversation.client import (
    OPTIONS_MODELS_TIMEOUT,
    LumoApiError,
    LumoAuthError,
    LumoConnectionError,
)
from custom_components.lumo_conversation.config_flow import LumoOptionsFlow
from custom_components.lumo_conversation.const import (
    CONF_EXPIRES,
    CONF_EXPIRES_IN,
    CONF_MAX_TOKENS,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

VALIDATE = "custom_components.lumo_conversation.client.LumoClient.async_validate_key"
LIST_MODELS = "custom_components.lumo_conversation.client.LumoClient.async_list_models"


async def test_user_flow(hass: HomeAssistant) -> None:
    """A working key creates the entry with default options."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    with (
        patch(VALIDATE),
        patch(
            "custom_components.lumo_conversation.async_setup_entry", return_value=True
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: " key "}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_API_KEY: "key"}
    assert result["options"]["chat_model"] == "lumo-lite"
    assert result["options"][CONF_LLM_HASS_API] == ["assist"]


@pytest.mark.parametrize(
    ("error", "expected", "message"),
    [
        (LumoAuthError("Invalid or expired API key"), "invalid_auth", True),
        (LumoConnectionError("x"), "cannot_connect", False),
        (LumoApiError("x", 429), "rate_limited", True),
        (LumoApiError("x", 500), "api_error", True),
    ],
)
async def test_user_flow_errors(hass: HomeAssistant, error, expected, message) -> None:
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
    # The reason the API gave is available to the error text.
    assert (result["description_placeholders"] or {}) == (
        {"message": str(error)} if message else {}
    )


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


async def test_options_flow_without_model_list(
    hass: HomeAssistant, config_entry
) -> None:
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


def _day(offset: int) -> str:
    """Return the ISO date the given number of days from today."""
    return (dt_util.now().date() + timedelta(days=offset)).isoformat()


async def test_user_flow_with_expiry(hass: HomeAssistant) -> None:
    """The optional expiry date is stored next to the key."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with (
        patch(VALIDATE),
        patch(
            "custom_components.lumo_conversation.async_setup_entry", return_value=True
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_API_KEY: "key", CONF_EXPIRES_IN: "date", CONF_EXPIRES: _day(90)},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_API_KEY: "key", CONF_EXPIRES: _day(90)}


async def test_user_flow_expiry_in_past(hass: HomeAssistant) -> None:
    """A date that has passed is refused without checking the key."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_API_KEY: "key", CONF_EXPIRES_IN: "date", CONF_EXPIRES: _day(-1)},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_EXPIRES: "expiry_in_past"}
    validate.assert_not_called()


async def test_reauth_drops_old_expiry(hass: HomeAssistant, config_entry) -> None:
    """A new key without a date does not inherit the old key's date."""
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_EXPIRES: _day(30)}
    )
    await hass.async_block_till_done()

    result = await config_entry.start_reauth_flow(hass)
    with patch(VALIDATE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "new-key"}
        )
        await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert config_entry.data == {CONF_API_KEY: "new-key"}


async def test_reconfigure_new_key(
    hass: HomeAssistant, config_entry, caplog: pytest.LogCaptureFixture
) -> None:
    """Reconfiguring replaces a working key and its date without deprecation warnings."""
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch(VALIDATE):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_API_KEY: " new-key ",
                CONF_EXPIRES_IN: "date",
                CONF_EXPIRES: _day(365),
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == {CONF_API_KEY: "new-key", CONF_EXPIRES: _day(365)}
    assert config_entry.runtime_data._api_key == "new-key"
    assert "update listener" not in caplog.text


async def test_reconfigure_date_only(hass: HomeAssistant, config_entry) -> None:
    """Leaving the key empty keeps it, and the date can be set and cleared."""
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EXPIRES_IN: "date", CONF_EXPIRES: _day(60)}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == {CONF_API_KEY: "test-key", CONF_EXPIRES: _day(60)}
    validate.assert_not_called()

    # The date picker cannot be emptied, so "not set" overrides what it holds.
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EXPIRES_IN: "none", CONF_EXPIRES: _day(60)}
    )
    await hass.async_block_till_done()
    assert config_entry.data == {CONF_API_KEY: "test-key"}


async def test_reconfigure_rejected_key(hass: HomeAssistant, config_entry) -> None:
    """A rejected new key leaves the entry untouched."""
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(VALIDATE, side_effect=LumoAuthError("x")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "bad"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert config_entry.data == {CONF_API_KEY: "test-key"}


@pytest.mark.parametrize("days", [30, 90, 180, 365])
async def test_quick_expiry(hass: HomeAssistant, config_entry, days) -> None:
    """A quick choice sets the date that many days from today, over the date field."""
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EXPIRES_IN: str(days), CONF_EXPIRES: _day(-5)}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == {CONF_API_KEY: "test-key", CONF_EXPIRES: _day(days)}


async def test_quick_expiry_on_setup(hass: HomeAssistant) -> None:
    """The quick choice also works when the key is first entered."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with (
        patch(VALIDATE),
        patch(
            "custom_components.lumo_conversation.async_setup_entry", return_value=True
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "key", CONF_EXPIRES_IN: "90"}
        )
    assert result["data"] == {CONF_API_KEY: "key", CONF_EXPIRES: _day(90)}


async def test_custom_date_needs_a_date(hass: HomeAssistant, config_entry) -> None:
    """Choosing a custom date without entering one is refused."""
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EXPIRES_IN: "date"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_EXPIRES: "expiry_required"}


async def test_reconfigure_duplicate_key_aborts(
    hass: HomeAssistant, config_entry
) -> None:
    """Reconfigure aborts without calling the API if another entry uses the key."""
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other Lumo",
        data={CONF_API_KEY: "pst_other"},
    )
    other.add_to_hass(hass)

    result = await config_entry.start_reconfigure_flow(hass)
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: " pst_other "}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    validate.assert_not_called()


async def test_reconfigure_same_key_allowed(hass: HomeAssistant, config_entry) -> None:
    """Re-entering the entry's own key does not abort as a duplicate."""
    result = await config_entry.start_reconfigure_flow(hass)
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: config_entry.data[CONF_API_KEY]}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    validate.assert_called_once()


async def test_reauth_duplicate_key_aborts(hass: HomeAssistant, config_entry) -> None:
    """Reauth aborts without calling the API if another entry uses the key."""
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Other Lumo",
        data={CONF_API_KEY: "pst_other"},
    )
    other.add_to_hass(hass)

    result = await config_entry.start_reauth_flow(hass)
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: " pst_other "}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    validate.assert_not_called()


async def test_reauth_same_key_allowed(hass: HomeAssistant, config_entry) -> None:
    """Re-entering the entry's own key during reauth does not abort as a duplicate."""
    result = await config_entry.start_reauth_flow(hass)
    with patch(VALIDATE) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: config_entry.data[CONF_API_KEY]}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    validate.assert_called_once()
