"""The Proton Lumo integration."""

from __future__ import annotations

from datetime import date, datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .client import LumoClient
from .const import CONF_EXPIRES, DOMAIN, EXPIRY_URGENT_DAYS, EXPIRY_WARNING_DAYS

PLATFORMS = [Platform.CONVERSATION]

# One issue per stage, so that dismissing the early warning does not hide the
# later ones.
ISSUE_EXPIRING = "key_expiring"
ISSUE_EXPIRING_SOON = "key_expiring_soon"
ISSUE_EXPIRED = "key_expired"
EXPIRY_ISSUES = (ISSUE_EXPIRING, ISSUE_EXPIRING_SOON, ISSUE_EXPIRED)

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
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    @callback
    def _check_expiry(_now: datetime | None = None) -> None:
        async_update_expiry_issue(hass, entry)

    _check_expiry()
    # Checked again just after each local midnight.
    entry.async_on_unload(
        async_track_time_change(hass, _check_expiry, hour=0, minute=0, second=10)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LumoConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: LumoConfigEntry) -> None:
    """Clear the expiry issues of a removed entry."""
    for issue in EXPIRY_ISSUES:
        ir.async_delete_issue(hass, DOMAIN, f"{issue}_{entry.entry_id}")


async def _async_update_listener(hass: HomeAssistant, entry: LumoConfigEntry) -> None:
    """Reload the entry when its data or options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _expiry_issue(expires: date | None, today: date) -> str | None:
    """Return the issue that applies to a key expiring on the given day."""
    if expires is None:
        return None
    days_left = (expires - today).days
    if days_left < 0:
        return ISSUE_EXPIRED
    if days_left <= EXPIRY_URGENT_DAYS:
        return ISSUE_EXPIRING_SOON
    if days_left <= EXPIRY_WARNING_DAYS:
        return ISSUE_EXPIRING
    return None


@callback
def async_update_expiry_issue(hass: HomeAssistant, entry: LumoConfigEntry) -> None:
    """Raise the repair issue matching the key's expiry date, and clear the others."""
    try:
        expires = date.fromisoformat(entry.data.get(CONF_EXPIRES) or "")
    except ValueError:
        expires = None
    active = _expiry_issue(expires, dt_util.now().date())

    for issue in EXPIRY_ISSUES:
        issue_id = f"{issue}_{entry.entry_id}"
        if issue != active:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
            continue
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=(
                ir.IssueSeverity.WARNING
                if issue == ISSUE_EXPIRING
                else ir.IssueSeverity.ERROR
            ),
            translation_key=issue,
            translation_placeholders={
                "name": entry.title,
                "date": expires.isoformat(),
            },
        )
