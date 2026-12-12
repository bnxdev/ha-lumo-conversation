"""The Proton Lumo integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import LumoClient

PLATFORMS = [Platform.CONVERSATION]

type LumoConfigEntry = ConfigEntry[LumoClient]


async def async_setup_entry(hass: HomeAssistant, entry: LumoConfigEntry) -> bool:
    """Set up Proton Lumo from a config entry.

    No request is made here. A key that stops working starts the
    reauthentication flow when it is next used.
    """
    entry.runtime_data = LumoClient(
        async_get_clientsession(hass), entry.data[CONF_API_KEY]
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LumoConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
