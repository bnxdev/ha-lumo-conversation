"""Home Assistant's test helpers, from whichever package is installed.

Home Assistant publishes them as pytest-homeassistant, since 2026.11. The
releases before that are tested with its predecessor, which has the same
helpers under another name.
"""

from __future__ import annotations

try:
    from pytest_homeassistant import plugins
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_mock_service,
    )
except ImportError:
    from pytest_homeassistant_custom_component import plugins
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_mock_service,
    )

__all__ = [
    "MockConfigEntry",
    "async_fire_time_changed",
    "async_mock_service",
    "plugins",
]
