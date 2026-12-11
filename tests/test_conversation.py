"""Tests for the Lumo conversation agent."""

from __future__ import annotations

import json

from homeassistant.components import conversation
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent

from custom_components.lumo_conversation.client import LumoApiError, LumoAuthError
from custom_components.lumo_conversation.const import DOMAIN

from .conftest import text_chunk

AGENT = "conversation.proton_lumo_conversation"


async def test_text_reply(hass: HomeAssistant, config_entry, fake_stream) -> None:
    """A streamed text answer becomes the spoken reply."""
    fake_stream.responses = [
        [text_chunk("Hello"), text_chunk(" there", "stop"), {"usage": {"prompt_tokens": 5, "completion_tokens": 2}}]
    ]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ACTION_DONE
    assert result.response.speech["plain"]["speech"] == "Hello there"

    payload = fake_stream.payloads[0]
    assert payload["model"] == "lumo-lite"
    assert "reasoning_effort" not in payload
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert payload["messages"][-1]["content"] == "hi"
    assert payload["tools"]
    assert all(tool["type"] == "function" for tool in payload["tools"])
    # The whole request, tool schemas included, must be plain JSON.
    json.dumps(payload)


async def test_tool_call_round_trip(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Split tool call arguments are joined and the result is sent back."""
    fake_stream.responses = [
        [
            {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_1",
                                    "function": {"name": "HassTurnOn", "arguments": '{"na'},
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "function": {"arguments": 'me": "lamp"}'}}
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        ],
        [text_chunk("Done", "stop")],
    ]

    result = await conversation.async_converse(
        hass, "turn on the lamp", None, Context(), agent_id=AGENT
    )

    assert result.response.speech["plain"]["speech"] == "Done"
    assert len(fake_stream.payloads) == 2
    messages = fake_stream.payloads[1]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"]
    call = messages[2]["tool_calls"][0]
    assert call["id"] == "call_1"
    assert call["function"]["name"] == "HassTurnOn"
    assert json.loads(call["function"]["arguments"]) == {"name": "lamp"}
    assert messages[3]["tool_call_id"] == "call_1"


async def test_whole_tool_calls_without_index(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Two complete tool calls without an index stay separate."""
    fake_stream.responses = [
        [
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"id": "a", "function": {"name": "HassTurnOn", "arguments": '{"name": "one"}'}},
                                {"id": "b", "function": {"name": "HassTurnOff", "arguments": {"name": "two"}}},
                            ]
                        }
                    }
                ]
            }
        ],
        [text_chunk("Ok", "stop")],
    ]

    await conversation.async_converse(hass, "do it", None, Context(), agent_id=AGENT)

    messages = fake_stream.payloads[1]["messages"]
    calls = messages[2]["tool_calls"]
    assert [c["id"] for c in calls] == ["a", "b"]
    assert json.loads(calls[1]["function"]["arguments"]) == {"name": "two"}
    assert [m["tool_call_id"] for m in messages[3:]] == ["a", "b"]


async def test_history_is_kept(hass: HomeAssistant, config_entry, fake_stream) -> None:
    """A follow-up in the same conversation carries the earlier turns."""
    fake_stream.responses = [[text_chunk("One", "stop")], [text_chunk("Two", "stop")]]

    first = await conversation.async_converse(hass, "a", None, Context(), agent_id=AGENT)
    await conversation.async_converse(
        hass, "b", first.conversation_id, Context(), agent_id=AGENT
    )

    assert [m["role"] for m in fake_stream.payloads[1]["messages"]] == [
        "system",
        "user",
        "assistant",
        "user",
    ]


async def test_api_error(hass: HomeAssistant, config_entry, fake_stream) -> None:
    """An API error gives an error response instead of a crash."""
    fake_stream.responses = [LumoApiError("boom", 500)]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR


async def test_auth_error_starts_reauth(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """A rejected key starts the reauthentication flow."""
    fake_stream.responses = [LumoAuthError("nope")]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )
    await hass.async_block_till_done()

    assert result.response.response_type == intent.IntentResponseType.ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_options_reach_the_request(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Model, reasoning, token limit and web search are sent; no APIs means chat only."""
    hass.config_entries.async_update_entry(
        config_entry,
        options={
            "chat_model": "lumo-max",
            "reasoning_effort": "high",
            "max_tokens": 300,
            "web_search": True,
            "prompt": "Be brief.",
        },
    )
    await hass.async_block_till_done()
    fake_stream.responses = [[text_chunk("Hi", "stop")]]

    await conversation.async_converse(hass, "hi", None, Context(), agent_id=AGENT)

    payload = fake_stream.payloads[0]
    assert payload["model"] == "lumo-max"
    assert payload["reasoning_effort"] == "high"
    assert payload["max_tokens"] == 300
    assert payload["tools"] == [{"name": "web_search"}]
    assert "Be brief." in payload["messages"][0]["content"]
