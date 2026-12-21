"""Tests for the repair issues raised before the API key expires."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.lumo_conversation.const import (
    CONF_EXPIRES,
    CONF_EXPIRES_IN,
    DOMAIN,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

ISSUES = ("key_expiring", "key_expiring_soon", "key_expired")


async def _setup(hass: HomeAssistant, days_left: int | None) -> MockConfigEntry:
    """Set up an entry whose key expires the given number of days from today."""
    data = {CONF_API_KEY: "test-key"}
    if days_left is not None:
        data[CONF_EXPIRES] = (
            dt_util.now().date() + timedelta(days=days_left)
        ).isoformat()
    entry = MockConfigEntry(domain=DOMAIN, title="Lumo", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _active(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, ir.IssueEntry]:
    """Return the expiry issues that exist for the entry, by stage."""
    registry = ir.async_get(hass)
    return {
        name: issue
        for name in ISSUES
        if (issue := registry.async_get_issue(DOMAIN, f"{name}_{entry.entry_id}"))
    }


@pytest.mark.parametrize(
    ("days_left", "expected", "severity"),
    [
        (None, None, None),
        (15, None, None),
        (14, "key_expiring", ir.IssueSeverity.WARNING),
        (4, "key_expiring", ir.IssueSeverity.WARNING),
        (3, "key_expiring_soon", ir.IssueSeverity.ERROR),
        (0, "key_expiring_soon", ir.IssueSeverity.ERROR),
        (-1, "key_expired", ir.IssueSeverity.ERROR),
    ],
)
async def test_issue_by_days_left(
    hass: HomeAssistant, days_left, expected, severity
) -> None:
    """The issue follows the number of days left."""
    entry = await _setup(hass, days_left)
    issues = _active(hass, entry)
    assert list(issues) == ([expected] if expected else [])
    if expected:
        assert issues[expected].severity is severity
        assert issues[expected].translation_placeholders == {
            "name": "Lumo",
            "date": entry.data[CONF_EXPIRES],
        }


async def test_issue_advances_over_time(hass: HomeAssistant, freezer) -> None:
    """The nightly check raises the warning, then replaces it with the urgent one."""
    entry = await _setup(hass, 15)
    assert not _active(hass, entry)

    for days, expected in (
        (1, "key_expiring"),
        (11, "key_expiring_soon"),
        (4, "key_expired"),
    ):
        freezer.tick(timedelta(days=days))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert list(_active(hass, entry)) == [expected]


async def test_new_date_clears_issue(hass: HomeAssistant) -> None:
    """Entering a later date removes the issue."""
    entry = await _setup(hass, 2)
    assert list(_active(hass, entry)) == ["key_expiring_soon"]

    later = (dt_util.now().date() + timedelta(days=90)).isoformat()
    result = await entry.start_reconfigure_flow(hass)
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EXPIRES_IN: "date", CONF_EXPIRES: later}
    )
    await hass.async_block_till_done()
    assert not _active(hass, entry)


async def test_removing_entry_clears_issue(hass: HomeAssistant) -> None:
    """Removing the integration removes its issue."""
    entry = await _setup(hass, 2)
    assert _active(hass, entry)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not _active(hass, entry)
