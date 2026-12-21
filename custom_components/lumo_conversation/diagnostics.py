"""Diagnostics for the Proton Lumo integration.

Downloaded from the integration's page, to attach to a bug report. Nothing
in it is private: the API key is left out, and so is the text of the
instructions.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir, llm

from . import EXPIRY_ISSUES, LumoConfigEntry
from .const import CONF_PROMPT, DOMAIN

TO_REDACT = {CONF_API_KEY}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LumoConfigEntry
) -> dict[str, Any]:
    """Return the diagnostics of a config entry."""
    options = dict(entry.options)
    # The instructions are the user's own words, so only their size is given.
    if (prompt := options.get(CONF_PROMPT)) is not None:
        options[CONF_PROMPT] = (
            "default"
            if prompt == llm.DEFAULT_INSTRUCTIONS_PROMPT
            else f"custom, {len(prompt)} characters"
        )

    issues = ir.async_get(hass)
    return {
        "entry": {
            "version": entry.version,
            "state": entry.state.value,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": options,
        },
        "expiry_issues": [
            issue
            for issue in EXPIRY_ISSUES
            if issues.async_get_issue(DOMAIN, f"{issue}_{entry.entry_id}")
        ],
    }
