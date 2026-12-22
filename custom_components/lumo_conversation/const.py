"""Constants for the Proton Lumo integration."""

import logging

DOMAIN = "lumo_conversation"
LOGGER = logging.getLogger(__package__)

BASE_URL = "https://lumo-api.proton.me/v1"

CONF_CHAT_MODEL = "chat_model"
# Day the API key expires, as an ISO date. Optional, entered by the user.
CONF_EXPIRES = "expires"
# Form only: how the expiry date is given. EXPIRES_IN_NONE for no date,
# EXPIRES_IN_DATE to use the date field, or a number of days from today.
# Never stored.
CONF_EXPIRES_IN = "expires_in"
EXPIRES_IN_NONE = "none"
EXPIRES_IN_DATE = "date"
EXPIRES_IN_DAYS = ["30", "90", "180", "365"]
CONF_MAX_TOKENS = "max_tokens"
CONF_PROMPT = "prompt"
CONF_REASONING_EFFORT = "reasoning_effort"
CONF_WEB_SEARCH = "web_search"

DEFAULT_CHAT_MODEL = "lumo-lite"
DEFAULT_REASONING_EFFORT = "none"
REASONING_EFFORTS = ["none", "medium", "high", "max"]

# Used when the model list cannot be fetched.
FALLBACK_MODELS = ["lumo-lite", "lumo-max", "apertus-15"]

# Upper bound on model <-> tool round trips for a single user message.
MAX_TOOL_ITERATIONS = 10

# Days before the key expires at which a repair issue is raised, and at which
# it becomes urgent.
EXPIRY_WARNING_DAYS = 14
EXPIRY_URGENT_DAYS = 3
