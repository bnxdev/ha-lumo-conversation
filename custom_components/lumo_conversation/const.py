"""Constants for the Proton Lumo integration."""

import logging

DOMAIN = "lumo_conversation"
LOGGER = logging.getLogger(__package__)

BASE_URL = "https://lumo-api.proton.me/v1"

CONF_CHAT_MODEL = "chat_model"
CONF_MAX_TOKENS = "max_tokens"
CONF_PROMPT = "prompt"
CONF_REASONING_EFFORT = "reasoning_effort"
CONF_WEB_SEARCH = "web_search"

DEFAULT_CHAT_MODEL = "lumo-lite"
DEFAULT_REASONING_EFFORT = "none"
REASONING_EFFORTS = ["none", "medium", "high", "max"]

# Used when the model list cannot be fetched.
FALLBACK_MODELS = ["lumo-lite", "lumo-max"]

# Upper bound on model <-> tool round trips for a single user message.
MAX_TOOL_ITERATIONS = 10
