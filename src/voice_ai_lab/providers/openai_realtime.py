"""OpenAI Realtime speech over the primary server WebSocket."""

import asyncio
from collections.abc import AsyncIterator
from urllib.parse import urlencode
from uuid import uuid4

from ..contracts import Audio, ProviderConfig, ProviderError, SpeechStarted, Summary, ToolCall, ToolSpec, TurnDone, Usage
from . import provider_family
from ._transport import (
    MAX_TOOL_BYTES,
    SocketProvider,
    audio_data,
    audio_text,
    auth_header,
    identifier,
    json_object,
    json_text,
    object_or_empty,
    realtime_usage,
    voice_instructions,
)

PCMU = {"type": "audio/pcmu"}
SUPPORTED_MODELS = frozenset({"gpt-realtime-2.1"})
_AUDIO_EVENTS = frozenset({"response.output_audio.delta"})
_SUMMARY_METADATA = "voice_ai_lab_summary"


def function_tools(tools: tuple[ToolSpec, ...]) -> list[dict]:
    return [
        {"type": "function", "name": tool.name, "description": tool.description, "parameters": tool.parameters}
        for tool in tools
    ]


def require_paired_format(session: object, expected_input: dict = PCMU, expected_output: dict | None = None) -> None:
    audio = object_or_empty(object_or_empty(session).get("audio"))
    for direction, expected in (("input", expected_input), ("output", expected_output or expected_input)):
        format_info = object_or_empty(object_or_empty(audio.get(direction)).get("format"))
        if any(format_info.get(field) != value for field, value in expected.items()):
            raise ProviderError("provider_protocol")


class OpenAIRealtimeProvider(SocketProvider):
    family = "openai_realtime"
    audio_events = _AUDIO_EVENTS
    turn_modes = frozenset({"server_vad", "semantic_vad"})
    _bytes_per_ms = 8

    def __init__(self, **transport_options) -> None:
        super().__init__(**transport_options)
        self._tools: frozenset[str] = frozenset()
        self._pending_tools: dict[str, str] = {}
        self._audio_part: tuple[str, str, int] | None = None
        self._audio_bytes = 0
        self._interrupted_response: str | None = None
        self._summary_instructions = ""
        self._summary_requested = False

    def _session(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> dict:
        if provider_family(config.vendor, config.model) != self.family or config.turn_detection not in self.turn_modes:
            raise ProviderError("provider_configuration")
        self._tools = frozenset(tool.name for tool in tools)
        session = {
            "type": "realtime",
            "instructions": voice_instructions(config),
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": PCMU,
                    "turn_detection": {
                        "type": config.turn_detection,
                        "create_response": True,
                        "interrupt_response": True,
                    },
                },
                "output": {"format": PCMU, "voice": config.voice},
            },
            "tools": function_tools(tools),
            "tool_choice": "auto" if tools else "none",
        }
        session["audio"]["input"]["turn_detection"].update(config.options.get("vad", {}))
        if config.max_output_tokens is not None:
            session["max_output_tokens"] = config.max_output_tokens
        return session

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        session = self._session(config, tools)
        instructions = config.options.get("summary_instructions", "")
        if not isinstance(instructions, str) or len(instructions) > 256:
            raise ProviderError("provider_configuration")
        self._summary_instructions = instructions
        query = urlencode({"model": config.model})
        await self._connect(f"wss://api.openai.com/v1/realtime?{query}", auth_header(config.api_key))
        await self._expect("session.created")
        await self._send({"type": "session.update", "session": session})
        updated = await self._expect("session.updated")
        require_paired_format(updated.get("session"))

    async def send_audio(self, pcmu: bytes) -> None:
        await self._send({"type": "input_audio_buffer.append", "audio": audio_text(pcmu)})

    async def interrupt(self, played_ms: int) -> None:
        if self._audio_part is None:
            return
        response_id, item_id, content_index = self._audio_part
        audio_end_ms = min(max(0, played_ms), self._audio_bytes // self._bytes_per_ms)
        self._interrupted_response = response_id
        self._audio_part = None
        self._audio_bytes = 0
        await self._send(
            {
                "type": "conversation.item.truncate",
                "item_id": item_id,
                "content_index": content_index,
                "audio_end_ms": audio_end_ms,
            }
        )

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        if self._pending_tools.get(call_id) != name or not isinstance(result, dict):
            raise ProviderError("provider_protocol")
        output = json_text(result, MAX_TOOL_BYTES)
        messages = [
            {
                "type": "conversation.item.create",
                "item": {"type": "function_call_output", "call_id": call_id, "output": output},
            }
        ]
        del self._pending_tools[call_id]
        if not self._pending_tools:
            messages.append({"type": "response.create"})
        await self._send(*messages)

    async def farewell(self, text: str) -> bool:
        if not isinstance(text, str) or not 1 <= len(text) <= 256:
            raise ProviderError("provider_configuration")
        await self._send({
            "type": "response.create",
            "response": {
                "output_modalities": ["audio"],
                "tool_choice": "none",
                "max_output_tokens": 128,
                "instructions": f"Say this one line to finish the call: {text}",
            },
        })
        return True

    async def summarize(self) -> Summary | None:
        # The call loop joins its event reader before requesting a summary.
        if not self._summary_instructions or self._summary_requested:
            return None
        self._summary_requested = True
        summary_id = uuid4().hex
        try:
            async with asyncio.timeout(3.0):
                await self._send({
                    "type": "response.create",
                    "response": {
                        "conversation": "none",
                        "output_modalities": ["text"],
                        "tool_choice": "none",
                        "max_output_tokens": 128,
                        "metadata": {_SUMMARY_METADATA: summary_id},
                        "instructions": (
                            "Summarize only the synthetic lab task and its outcome. "
                            "Use one plain-text sentence of at most 240 characters. "
                            "Omit all names, identifiers, contact information, quotes and credentials. "
                            f"Task guidance: {self._summary_instructions}"
                        ),
                    },
                })
                while True:
                    event = await self._receive()
                    if event.get("type") == "response.done":
                        response = object_or_empty(event.get("response"))
                        if object_or_empty(response.get("metadata")).get(_SUMMARY_METADATA) == summary_id:
                            return self._summary_result(response)
        except TimeoutError:
            return None

    def _summary_result(self, response: dict) -> Summary | None:
        usage = realtime_usage(response.get("usage"))
        output = response.get("output")
        if response.get("status") == "completed" and isinstance(output, list) and len(output) == 1:
            item = object_or_empty(output[0])
            content = item.get("content")
            if item.get("type") == "message" and isinstance(content, list) and len(content) == 1:
                part = object_or_empty(content[0])
                text = part.get("text")
                if part.get("type") == "output_text" and isinstance(text, str) and len(text) <= 240:
                    normalized = " ".join(text.split())
                    if normalized and all(character.isalpha() or character in " .,'-" for character in normalized):
                        return Summary(normalized, usage)
        return Summary("", usage) if usage else None

    def _audio(self, event: dict) -> Audio | None:
        response_id = identifier(event.get("response_id"))
        if response_id == self._interrupted_response:
            return None
        item_id = identifier(event.get("item_id"))
        content_index = event.get("content_index")
        if type(content_index) is not int or not 0 <= content_index <= 32:
            raise ProviderError("provider_protocol")
        audio_part = (response_id, item_id, content_index)
        if self._audio_part != audio_part:
            self._audio_part = audio_part
            self._audio_bytes = 0
        data = audio_data(event.get("delta"))
        self._audio_bytes += len(data)
        pcmu = self._decode_audio(data)
        return Audio(pcmu) if pcmu else None

    def _decode_audio(self, data: bytes) -> bytes:
        return data

    def _finish_audio(self, status: object) -> bytes:
        return b""

    def _completed_tools(self, response: dict) -> list[ToolCall]:
        if response.get("status") == "completed":
            return self._register_tools(response.get("output", []))
        return []

    def _observe_event(self, event_type: str, event: dict) -> None:
        pass

    def _register_tools(self, output: object) -> list[ToolCall]:
        if not isinstance(output, list) or len(output) > 32:
            raise ProviderError("provider_protocol")
        calls = []
        for raw_item in output:
            item = object_or_empty(raw_item)
            if item.get("type") != "function_call":
                continue
            call_id = identifier(item.get("call_id"))
            name = identifier(item.get("name"))
            if name not in self._tools or call_id in self._pending_tools or len(self._pending_tools) >= 16:
                raise ProviderError("provider_protocol")
            arguments = json_object(item.get("arguments"), MAX_TOOL_BYTES)
            self._pending_tools[call_id] = name
            calls.append(ToolCall(call_id, name, arguments))
        return calls

    async def events(self) -> AsyncIterator[Audio | SpeechStarted | ToolCall | TurnDone | Usage]:
        while not self._closing:
            event = await self._receive()
            event_type = event.get("type")
            if not isinstance(event_type, str):
                raise ProviderError("provider_protocol")
            self._observe_event(event_type, event)
            if event_type in self.audio_events:
                audio = self._audio(event)
                if audio is not None:
                    yield audio
            elif event_type == "input_audio_buffer.speech_started":
                yield SpeechStarted()
            elif event_type == "response.done":
                response = object_or_empty(event.get("response"))
                status = response.get("status")
                if status in ("failed", "incomplete"):
                    raise ProviderError("provider_rejected")
                tail = self._finish_audio(status)
                if tail:
                    yield Audio(tail)
                usage = realtime_usage(response.get("usage"))
                if usage:
                    yield Usage(usage)
                calls = self._completed_tools(response)
                yield TurnDone()
                for call in calls:
                    yield call
