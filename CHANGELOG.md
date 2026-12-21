# Changelog

## Unreleased

- Errors now show the reason the Lumo API gives. Only a rejected key (HTTP 401) will ask for a new key.
- Retry on transient failures (HTTP 429, 502, 503 or 504)
- Error messages of the conversation agent moved to the translation files
- Linting and type checking with ruff and mypy
- Translations for 16 languages, made by machine with the Proton Translate API

## 1.2.0 - 2026-12-19

- **Breaking change:** Remove legacy `AbstractConversationAgent` / `conversation.async_set_agent` registration. Anyone referencing `agent_id` by config entry ID in automations or pipelines must switch to the entity ID (for example `conversation.proton_lumo_conversation`).
- Prevent configuring duplicate API keys across entries in reconfigure and reauthentication flows.
- Cache the model list for 15 minutes per client session and shorten the options-flow model fetch timeout to 4 seconds.
- Switch to `OptionsFlowWithReload` (removing the legacy config entry update listener) for Home Assistant 2026.12 compatibility.
- Fix clearing the maximum response tokens option in the options flow.
- Forward reasoning tokens to Home Assistant's thinking content and return clear errors when reasoning exhausts `max_tokens` or when the maximum tool-call iterations are reached.
- Bound memory usage when reading SSE streams (2 MiB), error response bodies (64 KiB), and image attachments (20 MiB), and avoid re-encoding attachments across tool-call iterations.

## 1.1.0 - 2026-12-18

- Optional expiry date for the API key, with a repair issue 14 and 3 days before it expires.
- Reconfigure step to replace the API key or change its expiry date at any time.

## 1.0.0 - 2026-12-11

First release.

- Proton Lumo as a conversation agent for Assist, with streamed replies.
- Home control through the Assist API (tool calling).
- Setup and re-authentication from the UI with a Lumo API key.
- Options for model, instructions, reasoning effort, web search and a response token limit.
