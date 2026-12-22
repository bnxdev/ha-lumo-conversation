"""Tests for the Lumo conversation agent."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from unittest.mock import patch

import pytest

from custom_components.lumo_conversation import conversation as conv_mod
from custom_components.lumo_conversation.client import LumoApiError, LumoAuthError
from custom_components.lumo_conversation.const import DOMAIN, MAX_TOOL_ITERATIONS
from homeassistant.components import conversation
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import CONF_LLM_HASS_API
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session, intent

from .conftest import text_chunk

AGENT = "conversation.proton_lumo_conversation"
LOGGER_NAME = "custom_components.lumo_conversation"


async def test_text_reply(hass: HomeAssistant, config_entry, fake_stream) -> None:
    """A streamed text answer becomes the spoken reply."""
    fake_stream.responses = [
        [
            text_chunk("Hello"),
            text_chunk(" there", "stop"),
            {"usage": {"prompt_tokens": 5, "completion_tokens": 2}},
        ]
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
                                    "function": {
                                        "name": "HassTurnOn",
                                        "arguments": '{"na',
                                    },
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
                                {
                                    "id": "a",
                                    "function": {
                                        "name": "HassTurnOn",
                                        "arguments": '{"name": "one"}',
                                    },
                                },
                                {
                                    "id": "b",
                                    "function": {
                                        "name": "HassTurnOff",
                                        "arguments": {"name": "two"},
                                    },
                                },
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


async def test_tool_call_continued_without_index_or_id(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Arguments that follow with neither index nor id belong to the latest call."""
    fake_stream.responses = [
        [
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "function": {
                                        "name": "HassTurnOn",
                                        "arguments": '{"name": ',
                                    },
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
                            "tool_calls": [{"function": {"arguments": '"lamp"}'}}]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        ],
        [text_chunk("Ok", "stop")],
    ]

    await conversation.async_converse(hass, "do it", None, Context(), agent_id=AGENT)

    [call] = fake_stream.payloads[1]["messages"][2]["tool_calls"]
    assert call["id"] == "call_1"
    assert json.loads(call["function"]["arguments"]) == {"name": "lamp"}


async def test_unknown_llm_api_is_answered_without_a_request(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """When Home Assistant cannot prepare the chosen API, its error is the reply."""
    hass.config_entries.async_update_entry(
        config_entry, options={CONF_LLM_HASS_API: ["no_such_api"]}
    )

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert fake_stream.payloads == []


async def test_history_is_kept(hass: HomeAssistant, config_entry, fake_stream) -> None:
    """A follow-up in the same conversation carries the earlier turns."""
    fake_stream.responses = [[text_chunk("One", "stop")], [text_chunk("Two", "stop")]]

    first = await conversation.async_converse(
        hass, "a", None, Context(), agent_id=AGENT
    )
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
    """An API error gives an error response with the reason the API gave."""
    fake_stream.responses = [LumoApiError("boom", 500)]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )
    await hass.async_block_till_done()

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert "boom" in result.response.speech["plain"]["speech"]
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_auth_error_starts_reauth(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """A rejected key starts the reauthentication flow."""
    fake_stream.responses = [LumoAuthError("Invalid or expired API key")]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )
    await hass.async_block_till_done()

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert "Invalid or expired API key" in result.response.speech["plain"]["speech"]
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


async def test_image_attachment_encoded_once_across_tool_iterations(
    hass: HomeAssistant, config_entry, fake_stream, tmp_path: Path
) -> None:
    """Image attachments are base64-encoded and not re-read on tool iterations."""
    image_path = tmp_path / "photo.png"
    image_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    fake_stream.responses = [
        [
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_img",
                                    "function": {
                                        "name": "HassTurnOn",
                                        "arguments": '{"name": "lamp"}',
                                    },
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            }
        ],
        [text_chunk("Looks bright", "stop")],
    ]

    with (
        patch.object(
            conv_mod, "_encode_attachment", wraps=conv_mod._encode_attachment
        ) as encode_spy,
        chat_session.async_get_chat_session(hass) as session,
        conversation.async_get_chat_log(hass, session) as chat_log,
    ):
        chat_log.async_add_user_content(
            conversation.UserContent(
                content="What is in this image?",
                attachments=[
                    conversation.Attachment(
                        media_content_id="media-source://local/photo.png",
                        mime_type="image/png",
                        path=image_path,
                    )
                ],
            )
        )
        result = await conversation.async_converse(
            hass,
            "What is in this image?",
            session.conversation_id,
            Context(),
            agent_id=AGENT,
        )

    assert result.response.speech["plain"]["speech"] == "Looks bright"
    assert encode_spy.call_count == 1
    user_msg = fake_stream.payloads[0]["messages"][1]
    assert user_msg["role"] == "user"
    assert user_msg["content"][0] == {"type": "text", "text": "What is in this image?"}
    assert user_msg["content"][1]["type"] == "image_url"
    assert user_msg["content"][1]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )


async def test_non_image_attachment_rejected(
    hass: HomeAssistant, config_entry, fake_stream, tmp_path: Path
) -> None:
    """Non-image attachments return an error without calling the API."""
    pdf_path = tmp_path / "doc.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    with (
        chat_session.async_get_chat_session(hass) as session,
        conversation.async_get_chat_log(hass, session) as chat_log,
    ):
        chat_log.async_add_user_content(
            conversation.UserContent(
                content="Read this",
                attachments=[
                    conversation.Attachment(
                        media_content_id="media-source://local/doc.pdf",
                        mime_type="application/pdf",
                        path=pdf_path,
                    )
                ],
            )
        )
        result = await conversation.async_converse(
            hass,
            "Read this",
            session.conversation_id,
            Context(),
            agent_id=AGENT,
        )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert "image attachments" in result.response.speech["plain"]["speech"]
    assert fake_stream.payloads == []


async def test_oversized_image_attachment_rejected(
    hass: HomeAssistant, config_entry, fake_stream, tmp_path: Path, monkeypatch
) -> None:
    """Oversized image attachments are rejected via both stat() and bounded read."""
    monkeypatch.setattr(conv_mod, "MAX_ATTACHMENT_BYTES", 16)
    big_path = tmp_path / "huge.png"
    big_path.write_bytes(b"\x00" * 32)

    with pytest.raises(HomeAssistantError, match="size limit"):
        conv_mod._encode_attachment(big_path, "image/png")

    # Simulate a file that reports a small stat size (e.g. grows during read).
    class _SmallStat:
        st_size = 0

    monkeypatch.setattr(Path, "stat", lambda self: _SmallStat())
    with pytest.raises(HomeAssistantError, match="size limit"):
        conv_mod._encode_attachment(big_path, "image/png")


async def test_missing_image_attachment_raises_ha_error(
    hass: HomeAssistant, config_entry, tmp_path: Path
) -> None:
    """Missing or unreadable attachment files raise HomeAssistantError."""
    missing_path = tmp_path / "missing.png"

    with pytest.raises(
        HomeAssistantError, match=r"Could not read attachment missing\.png"
    ) as exc_info:
        conv_mod._encode_attachment(missing_path, "image/png")

    assert exc_info.value.translation_domain == DOMAIN
    assert exc_info.value.translation_key == "attachment_unreadable"


def test_every_error_has_a_text() -> None:
    """Each error raised by the agent has a text, with the placeholders it is given."""
    component = Path(conv_mod.__file__).parent
    texts = json.loads((component / "translations" / "en.json").read_text())[
        "exceptions"
    ]
    raised = re.findall(
        r'_error\(\s*"(\w+)"((?:,\s*\w+=[^,)]+(?:\([^)]*\))?)*)',
        (component / "conversation.py").read_text(),
    )
    assert raised

    used = set()
    for key, arguments in raised:
        used.add(key)
        given = set(re.findall(r"(\w+)=", arguments))
        wanted = set(re.findall(r"{(\w+)}", texts[key]["message"]))
        assert wanted == given, key
    # And no text is left over from an error that is no longer raised.
    assert used == set(texts)


async def test_max_tool_iterations_exhausted(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Exceeding MAX_TOOL_ITERATIONS returns a clear error instead of silent failure."""
    tool_turn = [
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_loop",
                                "function": {
                                    "name": "HassTurnOn",
                                    "arguments": '{"name": "lamp"}',
                                },
                            }
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        }
    ]
    fake_stream.responses = [tool_turn for _ in range(MAX_TOOL_ITERATIONS)]

    result = await conversation.async_converse(
        hass, "loop forever", None, Context(), agent_id=AGENT
    )

    assert len(fake_stream.payloads) == MAX_TOOL_ITERATIONS
    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert (
        f"maximum of {MAX_TOOL_ITERATIONS} tool calls"
        in (result.response.speech["plain"]["speech"])
    )


@pytest.mark.parametrize(
    "chunks",
    [
        [],
        [
            {
                "choices": [
                    {
                        "delta": {"role": "assistant", "content": ""},
                        "finish_reason": "stop",
                    }
                ]
            }
        ],
    ],
)
async def test_empty_stream_returns_error(
    hass: HomeAssistant, config_entry, fake_stream, chunks
) -> None:
    """Streams with no text or tool calls return an error."""
    fake_stream.responses = [chunks]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert "empty response" in result.response.speech["plain"]["speech"]


async def test_reasoning_tokens_forwarded_to_thinking_content(
    hass: HomeAssistant, config_entry, fake_stream
) -> None:
    """Reasoning tokens are stored in thinking_content while content is spoken."""
    fake_stream.responses = [
        [
            {"choices": [{"delta": {"reasoning_content": "Step 1. "}}]},
            {"choices": [{"delta": {"reasoning": "Step 2."}}]},
            text_chunk("The answer is 42.", "stop"),
        ]
    ]

    with (
        chat_session.async_get_chat_session(hass) as session,
        conversation.async_get_chat_log(hass, session) as chat_log,
    ):
        result = await conversation.async_converse(
            hass,
            "what is the answer?",
            session.conversation_id,
            Context(),
            agent_id=AGENT,
        )

    assert result.response.response_type == intent.IntentResponseType.ACTION_DONE
    assert result.response.speech["plain"]["speech"] == "The answer is 42."
    assistant_msg = chat_log.content[-1]
    assert isinstance(assistant_msg, conversation.AssistantContent)
    if hasattr(assistant_msg, "thinking_content"):
        assert assistant_msg.thinking_content == "Step 1. Step 2."


@pytest.mark.parametrize(
    ("finish_reason", "expected_substr"),
    [
        ("length", "ran out of response tokens while reasoning"),
        ("stop", "reasoning without an answer"),
    ],
)
async def test_reasoning_only_stream_returns_error(
    hass: HomeAssistant, config_entry, fake_stream, finish_reason, expected_substr
) -> None:
    """Reasoning-only streams do not return a silent blank response."""
    fake_stream.responses = [
        [
            {
                "choices": [
                    {
                        "delta": {"reasoning_content": "Thinking hard..."},
                        "finish_reason": finish_reason,
                    }
                ]
            }
        ]
    ]

    result = await conversation.async_converse(
        hass, "hard question", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert expected_substr in result.response.speech["plain"]["speech"]


@pytest.mark.parametrize("bad_args", ["{not json", '["not", "a", "dict"]'])
async def test_invalid_tool_call_arguments_return_error(
    hass: HomeAssistant, config_entry, fake_stream, bad_args
) -> None:
    """Malformed or non-object tool arguments return a clean error."""
    fake_stream.responses = [
        [
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_bad",
                                    "function": {
                                        "name": "HassTurnOn",
                                        "arguments": bad_args,
                                    },
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            }
        ]
    ]

    result = await conversation.async_converse(
        hass, "turn on lamp", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    assert "invalid arguments" in result.response.speech["plain"]["speech"]


async def test_failed_turn_is_logged(
    hass: HomeAssistant, config_entry, fake_stream, caplog: pytest.LogCaptureFixture
) -> None:
    """A turn that fails leaves a line in the log, which Home Assistant does not write."""
    fake_stream.responses = [[{"choices": [{"delta": {}, "finish_reason": "stop"}]}]]

    result = await conversation.async_converse(
        hass, "hi", None, Context(), agent_id=AGENT
    )

    assert result.response.response_type == intent.IntentResponseType.ERROR
    records = [
        r
        for r in caplog.records
        if r.name == LOGGER_NAME and r.levelno >= logging.WARNING
    ]
    assert [(r.levelno, r.getMessage()) for r in records] == [
        (
            logging.WARNING,
            "Lumo could not answer (empty_response): Lumo returned an empty response",
        )
    ]


async def test_api_failure_is_logged_as_error(
    hass: HomeAssistant, config_entry, fake_stream, caplog: pytest.LogCaptureFixture
) -> None:
    """A failure of the API is logged once, as an error."""
    fake_stream.responses = [LumoApiError("boom", 500)]

    await conversation.async_converse(hass, "hi", None, Context(), agent_id=AGENT)

    records = [
        r
        for r in caplog.records
        if r.name == LOGGER_NAME and r.levelno >= logging.WARNING
    ]
    assert [(r.levelno, r.getMessage()) for r in records] == [
        (
            logging.ERROR,
            "Lumo could not answer (api_error): Error talking to the Lumo API: boom",
        )
    ]


async def test_debug_log_has_no_message_text(
    hass: HomeAssistant, config_entry, fake_stream, caplog: pytest.LogCaptureFixture
) -> None:
    """Debug logging describes the request and the answer without their text."""
    caplog.set_level(logging.DEBUG, logger=LOGGER_NAME)
    fake_stream.responses = [
        [
            text_chunk("The door code is 1234", "stop"),
            {"usage": {"prompt_tokens": 50, "completion_tokens": 7}},
        ]
    ]

    await conversation.async_converse(
        hass, "what is my secret door code", None, Context(), agent_id=AGENT
    )

    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER_NAME]
    assert len(messages) == 2
    assert messages[0].startswith("Request 1 to Lumo: model=lumo-lite, messages=2, ")
    assert messages[1] == (
        "Lumo answered: finish_reason=stop, text=True, reasoning=False, "
        "tool_calls=[], input_tokens=50, output_tokens=7"
    )
    assert not any("door code" in message for message in messages)
