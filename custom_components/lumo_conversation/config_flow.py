"""Config flow for the Proton Lumo integration."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

try:
    # Home Assistant 2026.x builds its forms with probatio.
    import probatio as vol
except ImportError:  # Older releases ship voluptuous instead.
    import voluptuous as vol  # type: ignore[no-redef, unused-ignore]

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, CONF_LLM_HASS_API
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TemplateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util

from .client import (
    OPTIONS_MODELS_TIMEOUT,
    LumoApiError,
    LumoAuthError,
    LumoClient,
    LumoConnectionError,
    LumoError,
)
from .const import (
    CONF_CHAT_MODEL,
    CONF_EXPIRES,
    CONF_EXPIRES_IN,
    CONF_MAX_TOKENS,
    CONF_PROMPT,
    CONF_REASONING_EFFORT,
    CONF_WEB_SEARCH,
    DEFAULT_CHAT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DOMAIN,
    EXPIRES_IN_DATE,
    EXPIRES_IN_DAYS,
    EXPIRES_IN_NONE,
    FALLBACK_MODELS,
    LOGGER,
    REASONING_EFFORTS,
)


def _key_schema(key_required: bool = True) -> vol.Schema:
    """Build the form for the API key and its optional expiry date."""
    key = vol.Required if key_required else vol.Optional
    return vol.Schema(
        {
            key(CONF_API_KEY): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Required(CONF_EXPIRES_IN, default=EXPIRES_IN_NONE): SelectSelector(
                SelectSelectorConfig(
                    options=[EXPIRES_IN_NONE, *EXPIRES_IN_DAYS, EXPIRES_IN_DATE],
                    mode=SelectSelectorMode.DROPDOWN,
                    translation_key=CONF_EXPIRES_IN,
                )
            ),
            vol.Optional(CONF_EXPIRES): DateSelector(),
        }
    )


def _resolve_expiry(user_input: dict[str, Any]) -> dict[str, Any]:
    """Apply the "Key expires" choice to the expiry date.

    A quick choice such as "90 days" becomes the date it stands for, and "not
    set" drops whatever is in the date field: the date picker cannot be
    emptied once it holds a date.
    """
    expires_in = user_input.get(CONF_EXPIRES_IN, EXPIRES_IN_NONE)
    if expires_in == EXPIRES_IN_DATE:
        return user_input
    if expires_in == EXPIRES_IN_NONE:
        return {k: v for k, v in user_input.items() if k != CONF_EXPIRES}
    expires = dt_util.now().date() + timedelta(days=int(expires_in))
    return {**user_input, CONF_EXPIRES: expires.isoformat()}


def _expiry_errors(user_input: dict[str, Any]) -> dict[str, str]:
    """Refuse a custom date that is missing or has already passed."""
    expires = user_input.get(CONF_EXPIRES)
    if not expires:
        if user_input.get(CONF_EXPIRES_IN) == EXPIRES_IN_DATE:
            return {CONF_EXPIRES: "expiry_required"}
        return {}
    if date.fromisoformat(expires) < dt_util.now().date():
        return {CONF_EXPIRES: "expiry_in_past"}
    return {}


def _entry_data(api_key: str, user_input: dict[str, Any]) -> dict[str, Any]:
    """Build the entry data, leaving the expiry date out when none was given."""
    data = {CONF_API_KEY: api_key}
    if expires := user_input.get(CONF_EXPIRES):
        data[CONF_EXPIRES] = expires
    return data


DEFAULT_OPTIONS = {
    CONF_CHAT_MODEL: DEFAULT_CHAT_MODEL,
    CONF_LLM_HASS_API: [llm.LLM_API_ASSIST],
    CONF_PROMPT: llm.DEFAULT_INSTRUCTIONS_PROMPT,
    CONF_REASONING_EFFORT: DEFAULT_REASONING_EFFORT,
    CONF_WEB_SEARCH: False,
}


async def _async_validate_key(
    hass: HomeAssistant, api_key: str, placeholders: dict[str, str]
) -> dict[str, str]:
    """Check an API key and return the form errors, empty when it works.

    The reason the API gave is put in ``placeholders``, for the error texts
    that show it.
    """
    client = LumoClient(async_get_clientsession(hass), api_key)
    try:
        await client.async_validate_key()
    except LumoConnectionError:
        return {"base": "cannot_connect"}
    except LumoError as err:
        placeholders["message"] = str(err)
        if isinstance(err, LumoAuthError):
            return {"base": "invalid_auth"}
        LOGGER.warning("Lumo API refused the key check: %s", err)
        if isinstance(err, LumoApiError) and err.status == 429:
            return {"base": "rate_limited"}
        return {"base": "api_error"}
    return {}


class LumoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Proton Lumo."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the API key."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            self._async_abort_entries_match({CONF_API_KEY: api_key})
            resolved = _resolve_expiry(user_input)
            errors = _expiry_errors(resolved) or await _async_validate_key(
                self.hass, api_key, placeholders
            )
            if not errors:
                return self.async_create_entry(
                    title="Proton Lumo Conversation",
                    data=_entry_data(api_key, resolved),
                    options=DEFAULT_OPTIONS,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_key_schema(), user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the key was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new API key."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            if api_key != entry.data[CONF_API_KEY]:
                self._async_abort_entries_match({CONF_API_KEY: api_key})
            resolved = _resolve_expiry(user_input)
            errors = _expiry_errors(resolved) or await _async_validate_key(
                self.hass, api_key, placeholders
            )
            if not errors:
                # The whole data is replaced: the old expiry date belonged to
                # the old key.
                return self.async_update_reload_and_abort(
                    entry, data=_entry_data(api_key, resolved)
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(_key_schema(), user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the API key, or change its expiry date, at any time.

        The key field may be left empty to keep the current key and only
        change the date.
        """
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            new_key = user_input.get(CONF_API_KEY, "").strip()
            if new_key and new_key != entry.data[CONF_API_KEY]:
                self._async_abort_entries_match({CONF_API_KEY: new_key})
            resolved = _resolve_expiry(user_input)
            errors = _expiry_errors(resolved)
            if new_key and not errors:
                errors = await _async_validate_key(self.hass, new_key, placeholders)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data=_entry_data(new_key or entry.data[CONF_API_KEY], resolved),
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _key_schema(key_required=False),
                user_input
                or {
                    CONF_EXPIRES_IN: (
                        EXPIRES_IN_DATE
                        if entry.data.get(CONF_EXPIRES)
                        else EXPIRES_IN_NONE
                    ),
                    CONF_EXPIRES: entry.data.get(CONF_EXPIRES),
                },
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow."""
        return LumoOptionsFlow()


class LumoOptionsFlow(OptionsFlowWithReload):
    """Options for the Lumo conversation agent."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            if not user_input.get(CONF_LLM_HASS_API):
                user_input.pop(CONF_LLM_HASS_API, None)
            if (max_tokens := user_input.get(CONF_MAX_TOKENS)) is None:
                user_input.pop(CONF_MAX_TOKENS, None)
            else:
                user_input[CONF_MAX_TOKENS] = int(max_tokens)
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_CHAT_MODEL, default=DEFAULT_CHAT_MODEL
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=await self._async_model_options(
                            options.get(CONF_CHAT_MODEL)
                        ),
                        mode=SelectSelectorMode.DROPDOWN,
                        custom_value=True,
                    )
                ),
                vol.Optional(CONF_PROMPT): TemplateSelector(),
                vol.Optional(CONF_LLM_HASS_API): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(label=api.name, value=api.id)
                            for api in llm.async_get_apis(self.hass)
                        ],
                        multiple=True,
                    )
                ),
                vol.Required(
                    CONF_REASONING_EFFORT, default=DEFAULT_REASONING_EFFORT
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=REASONING_EFFORTS,
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_REASONING_EFFORT,
                    )
                ),
                vol.Required(CONF_WEB_SEARCH, default=False): BooleanSelector(),
                vol.Optional(CONF_MAX_TOKENS): NumberSelector(
                    NumberSelectorConfig(min=1, step=1, mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, options),
        )

    async def _async_model_options(self, current: str | None) -> list[SelectOptionDict]:
        """Build the model choices from the API, with a fixed list as fallback."""
        try:
            models = await self.config_entry.runtime_data.async_list_models(
                use_cache=True, timeout=OPTIONS_MODELS_TIMEOUT
            )
        except (LumoError, AttributeError) as err:
            LOGGER.debug("Could not fetch the Lumo model list: %s", err)
            models = []
        choices = [
            SelectOptionDict(label=model.get("name") or model["id"], value=model["id"])
            for model in models
        ] or [SelectOptionDict(label=model, value=model) for model in FALLBACK_MODELS]
        if current and current not in {choice["value"] for choice in choices}:
            choices.append(SelectOptionDict(label=current, value=current))
        return choices
