"""Conversation agent backed by the Proton Lumo API."""

from __future__ import annotations

import base64
from collections.abc import AsyncGenerator
import json
import logging
from pathlib import Path
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.const import CONF_LLM_HASS_API, MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, llm
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import ulid as ulid_util

from . import LumoConfigEntry
from .client import LumoAuthError, LumoError
from .const import (
    CONF_CHAT_MODEL,
    CONF_MAX_TOKENS,
    CONF_PROMPT,
    CONF_REASONING_EFFORT,
    CONF_WEB_SEARCH,
    DEFAULT_CHAT_MODEL,
    DEFAULT_REASONING_EFFORT,
    DOMAIN,
    LOGGER,
    MAX_TOOL_ITERATIONS,
)

try:
    # Home Assistant 2026.x describes tool parameters with probatio.
    from probatio import to_openapi as _schema_to_openapi
except ImportError:  # Older releases ship voluptuous-openapi instead.
    from voluptuous_openapi import (  # type: ignore[import-not-found, no-redef, unused-ignore]
        convert as _schema_to_openapi,
    )

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LumoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the conversation entity."""
    async_add_entities([LumoConversationEntity(entry)])


def _error(key: str, **placeholders: str) -> HomeAssistantError:
    """Build an error whose text is in the "exceptions" part of the translations."""
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _format_tool(tool: llm.Tool, custom_serializer: Any | None) -> dict[str, Any]:
    """Describe a Home Assistant tool in the OpenAI function format."""
    function: dict[str, Any] = {
        "name": tool.name,
        "parameters": _schema_to_openapi(
            tool.parameters, custom_serializer=custom_serializer
        ),
    }
    if tool.description:
        function["description"] = tool.description
    return {"type": "function", "function": function}


def _encode_attachment(path: Path, mime_type: str) -> dict[str, Any]:
    """Read an image from disk into an image_url content part."""
    size_error = _error(
        "attachment_too_large",
        name=path.name,
        limit=str(MAX_ATTACHMENT_BYTES // (1024 * 1024)),
    )
    try:
        if path.stat().st_size > MAX_ATTACHMENT_BYTES:
            raise size_error
        with path.open("rb") as file:
            raw = file.read(MAX_ATTACHMENT_BYTES + 1)
    except OSError as err:
        raise _error("attachment_unreadable", name=path.name, error=str(err)) from err
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise size_error
    data = base64.b64encode(raw).decode()
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime_type};base64,{data}"},
    }


async def _convert_content(
    hass: HomeAssistant, content: conversation.Content
) -> dict[str, Any] | None:
    """Convert one chat log item to a chat completions message."""
    if isinstance(content, conversation.ToolResultContent):
        # Home Assistant 2026.x wraps the data in `result`; before that it
        # was `tool_result`, which is now deprecated.
        if (result := getattr(content, "result", None)) is not None:
            data = result.data
        else:
            data = content.tool_result
        return {
            "role": "tool",
            "tool_call_id": content.tool_call_id,
            "content": json.dumps(data, default=str),
        }

    if isinstance(content, conversation.AssistantContent):
        message: dict[str, Any] = {"role": "assistant", "content": content.content}
        if content.tool_calls:
            message["tool_calls"] = [
                {
                    "id": tool_call.id,
                    "type": "function",
                    "function": {
                        "name": tool_call.tool_name,
                        "arguments": json.dumps(tool_call.tool_args),
                    },
                }
                for tool_call in content.tool_calls
            ]
        elif not content.content:
            # Nothing to send, and empty assistant messages are rejected.
            return None
        return message

    if isinstance(content, conversation.UserContent):
        attachments = getattr(content, "attachments", None)
        if not attachments:
            return {"role": "user", "content": content.content}
        parts: list[dict[str, Any]] = [{"type": "text", "text": content.content}]
        for attachment in attachments:
            if not attachment.mime_type.startswith("image/"):
                raise _error("attachment_not_image", mime_type=attachment.mime_type)
            parts.append(
                await hass.async_add_executor_job(
                    _encode_attachment, attachment.path, attachment.mime_type
                )
            )
        return {"role": "user", "content": parts}

    if isinstance(content, conversation.SystemContent):
        return {"role": "system", "content": content.content}

    return None


def _text_from_delta(content: Any) -> str:
    """Return the text of a delta, whose content is a string or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


async def _transform_stream(
    chat_log: conversation.ChatLog,
    stream: AsyncGenerator[dict[str, Any]],
) -> AsyncGenerator[conversation.AssistantContentDeltaDict]:
    """Turn chat completion chunks into Home Assistant chat log deltas.

    Text is passed on as it arrives. Tool calls are collected first, because
    their arguments can be split over several chunks, and sent at the end.
    """
    tool_calls: list[dict[str, Any]] = []
    slots: dict[int, dict[str, Any]] = {}
    started = False
    has_content = False
    has_thinking = False
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None

    async for chunk in stream:
        if chunk_usage := chunk.get("usage"):
            usage = chunk_usage
            chat_log.async_trace(
                {
                    "stats": {
                        "input_tokens": usage.get("prompt_tokens"),
                        "output_tokens": usage.get("completion_tokens"),
                    }
                }
            )

        if not (choices := chunk.get("choices")):
            continue
        choice = choices[0]
        if choice_finish := choice.get("finish_reason"):
            finish_reason = choice_finish
        delta = choice.get("delta") or {}

        if not started:
            yield {"role": "assistant"}
            started = True

        if reasoning := _text_from_delta(
            delta.get("reasoning_content") or delta.get("reasoning")
        ):
            has_thinking = True
            yield {"thinking_content": reasoning}

        if text := _text_from_delta(delta.get("content")):
            if text.strip():
                has_content = True
            yield {"content": text}

        for part in delta.get("tool_calls") or []:
            function = part.get("function") or {}
            index = part.get("index")
            call = slots.get(index) if index is not None else None
            if call is None and index is None and part.get("id"):
                # No index: a known id continues that call.
                call = next((c for c in tool_calls if c["id"] == part["id"]), None)
            if call is None and index is None and not part.get("id") and tool_calls:
                # Neither index nor id: a continuation of the latest call.
                call = tool_calls[-1]
            if call is None:
                call = {"id": None, "name": "", "arguments": ""}
                tool_calls.append(call)
                if index is not None:
                    slots[index] = call
            if part.get("id"):
                call["id"] = part["id"]
            if function.get("name"):
                call["name"] = function["name"]
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                call["arguments"] += arguments
            elif isinstance(arguments, dict):
                call["arguments"] = json.dumps(arguments)

    # What came back, without any of its text: safe to share in a bug report.
    LOGGER.debug(
        "Lumo answered: finish_reason=%s, text=%s, reasoning=%s, tool_calls=%s, "
        "input_tokens=%s, output_tokens=%s",
        finish_reason,
        has_content,
        has_thinking,
        [call["name"] for call in tool_calls],
        (usage or {}).get("prompt_tokens"),
        (usage or {}).get("completion_tokens"),
    )

    if not tool_calls:
        if not has_content:
            if has_thinking and finish_reason == "length":
                raise _error("out_of_tokens_while_reasoning")
            if has_thinking:
                raise _error("reasoning_without_answer")
            raise _error("empty_response")
        return

    inputs: list[llm.ToolInput] = []
    for call in tool_calls:
        try:
            tool_args = json.loads(call["arguments"]) if call["arguments"] else {}
        except ValueError as err:
            raise _error("invalid_tool_arguments", tool=call["name"]) from err
        if not isinstance(tool_args, dict):
            raise _error("invalid_tool_arguments", tool=call["name"])
        inputs.append(
            llm.ToolInput(
                id=call["id"] or ulid_util.ulid_now(),
                tool_name=call["name"],
                tool_args=tool_args,
            )
        )
    yield {"tool_calls": inputs}


class LumoConversationEntity(conversation.ConversationEntity):
    """Proton Lumo conversation agent."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supports_streaming = True

    def __init__(self, entry: LumoConfigEntry) -> None:
        """Initialize the agent."""
        self.entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Proton",
            model=entry.options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
            entry_type=dr.DeviceEntryType.SERVICE,
        )
        if entry.options.get(CONF_LLM_HASS_API):
            self._attr_supported_features = (
                conversation.ConversationEntityFeature.CONTROL
            )

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Return the supported languages."""
        return MATCH_ALL

    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        """Answer a user message."""
        options = self.entry.options

        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                options.get(CONF_LLM_HASS_API),
                options.get(CONF_PROMPT),
                user_input.extra_system_prompt,
            )
        except conversation.ConverseError as err:
            return err.as_conversation_result()

        try:
            await self._async_handle_chat_log(chat_log)
        except HomeAssistantError as err:
            # Home Assistant turns the error into the reply and logs nothing,
            # so it is logged here: every failed turn leaves a line behind.
            LOGGER.log(
                # An API failure was logged as an error before, and still is.
                logging.ERROR
                if err.translation_key == "api_error"
                else logging.WARNING,
                "Lumo could not answer (%s): %s",
                err.translation_key,
                err,
            )
            raise

        return conversation.async_get_result_from_chat_log(user_input, chat_log)

    async def _async_handle_chat_log(self, chat_log: conversation.ChatLog) -> None:
        """Query Lumo until it stops asking for tools."""
        options = self.entry.options
        client = self.entry.runtime_data

        payload: dict[str, Any] = {
            "model": options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
        }
        reasoning_effort = options.get(CONF_REASONING_EFFORT, DEFAULT_REASONING_EFFORT)
        if reasoning_effort != DEFAULT_REASONING_EFFORT:
            payload["reasoning_effort"] = reasoning_effort
        if max_tokens := options.get(CONF_MAX_TOKENS):
            payload["max_tokens"] = int(max_tokens)

        tools: list[dict[str, Any]] = []
        if chat_log.llm_api:
            tools = [
                _format_tool(tool, chat_log.llm_api.custom_serializer)
                for tool in chat_log.llm_api.tools
            ]
        if options.get(CONF_WEB_SEARCH):
            # Runs on Lumo's side; its result is folded into the answer.
            tools.append({"name": "web_search"})
        if tools:
            payload["tools"] = tools

        messages = [
            message
            for content in chat_log.content
            if (message := await _convert_content(self.hass, content))
        ]
        payload["messages"] = messages

        for iteration in range(1, MAX_TOOL_ITERATIONS + 1):
            # The shape of the request, without any of its text.
            LOGGER.debug(
                "Request %d to Lumo: model=%s, messages=%d, tools=%d, "
                "reasoning_effort=%s, max_tokens=%s",
                iteration,
                payload["model"],
                len(messages),
                len(tools),
                payload.get("reasoning_effort"),
                payload.get("max_tokens"),
            )
            try:
                async for content in chat_log.async_add_delta_content_stream(
                    self.entity_id,
                    _transform_stream(chat_log, client.async_stream_chat(payload)),
                ):
                    if message := await _convert_content(self.hass, content):
                        messages.append(message)
            except LumoAuthError as err:
                self.entry.async_start_reauth(self.hass)
                raise _error("key_rejected", message=str(err)) from err
            except LumoError as err:
                raise _error("api_error", message=str(err)) from err

            if not chat_log.unresponded_tool_results:
                break
        else:
            raise _error("too_many_tool_calls", limit=str(MAX_TOOL_ITERATIONS))
