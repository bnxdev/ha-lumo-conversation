# Changelog

## 1.1.0 - 2026-12-12

- Add a reconfigure flow to update the Lumo API key proactively from the UI.
- Cache the model list for 15 minutes per client session and shorten the options-flow model fetch timeout to 4 seconds.
- Switch to `OptionsFlowWithReload` (removing the legacy config entry update listener) for Home Assistant 2026.12 compatibility.
- Fix clearing the maximum response tokens option in the options flow.
- Forward reasoning tokens to Home Assistant's thinking content and return clear errors when reasoning exhausts `max_tokens` or when the maximum tool-call iterations are reached.
- Bound memory usage when reading SSE streams (2 MiB), error response bodies (64 KiB), and image attachments (20 MiB), and avoid re-encoding attachments across tool-call iterations.
- Remove legacy `AbstractConversationAgent` / `async_set_agent` registration; address the agent by its entity ID (`conversation.proton_lumo_conversation`) rather than the config entry ID.

## 1.0.0 - 2026-12-11

First release.

- Proton Lumo as a conversation agent for Assist, with streamed replies.
- Home control through the Assist API (tool calling).
- Setup and re-authentication from the UI with a Lumo API key.
- Options for model, instructions, reasoning effort, web search and a response token limit.
