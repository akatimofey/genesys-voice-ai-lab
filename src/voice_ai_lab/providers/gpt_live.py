"""GPT-Live primary WebSocket with native PCMU and managed Responses function tools."""

import asyncio
import math
from collections.abc import AsyncIterator

from ..contracts import Audio, ProviderConfig, ProviderError, ToolCall, ToolSpec, Usage
from . import provider_family
from ._transport import (
    MAX_TOOL_BYTES, SocketProvider, audio_data, audio_text, auth_header, identifier, json_object, json_text,
    object_or_empty, voice_instructions,
)
from .openai_realtime import function_tools

SUPPORTED_MODELS = frozenset({"gpt-live-1.1"})
_AUDIO_FORMAT = {"type": "audio/pcmu", "rate": 8000}
_BACKEND_MODEL = "gpt-6-luna"
_MAX_DELEGATIONS = 4
_BACKEND_INSTRUCTIONS = (
    "Reason about the synthetic lab task using the provided conversation context. "
    "Return a short text answer. Never request customer data or claim to use external tools."
)


class GPTLiveProvider(SocketProvider):
    def __init__(self, **transport_options) -> None:
        super().__init__(**transport_options)
        self._voice_seconds = 0.0
        self._ready = False
        self._finalizing = False
        self._finalized = False
        self._read_lock = asyncio.Lock()
        self._managed_responses: dict[str, str] | None = None
        self._response_ids: dict[str, str] = {}
        self._metered_responses: set[str] = set()
        self._tool_names: frozenset[str] = frozenset()
        self._calls: dict[str, dict[str, ToolCall]] = {}
        self._seen_calls: set[str] = set()
        self._waiting_for_tools: str | None = None
        self._continuation: str | None = None
        self._continuations = 0

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        if provider_family(config.vendor, config.model) != "gpt_live" or config.turn_detection not in {"native", "server_vad"}:
            raise ProviderError("provider_configuration")
        instructions = voice_instructions(config)
        delegation = self._delegation(config, tools)
        if self._managed_responses is None:
            instructions += "\nHandle the voice conversation directly without delegating work."
        else:
            instructions += (
                "\nHandle simple turns directly. Delegate only a synthetic task needing extra reasoning. "
                f"Use the reasoning backend at most {_MAX_DELEGATIONS} times during the call."
            )
        await self._connect("wss://api.openai.com/v1/live/sessions", auth_header(config.api_key))
        await self._send({
            "type": "session.start",
            "session": {
                "model": config.model,
                "instructions": instructions,
                "audio": {"format": _AUDIO_FORMAT, "output": {"voice": config.voice}},
                "delegation": delegation,
                "store": False,
            },
        })
        ready = await self._expect("session.started")
        session = object_or_empty(ready.get("session"))
        audio = object_or_empty(session.get("audio"))
        if audio.get("format") != _AUDIO_FORMAT:
            raise ProviderError("provider_protocol")
        if self._managed_responses is not None and object_or_empty(session.get("delegation")).get("type") != "responses":
            raise ProviderError("provider_protocol")
        self._ready = True

    def _delegation(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> dict:
        backend_model = config.options.get("gpt_live_backend_model")
        effort = config.options.get("gpt_live_reasoning_effort", "low")
        if backend_model is None:
            if tools or "gpt_live_reasoning_effort" in config.options:
                raise ProviderError("provider_configuration")
            return {"type": "client"}
        token_cap = 256 if config.max_output_tokens is None else config.max_output_tokens
        if backend_model != _BACKEND_MODEL or effort not in ("none", "low") or (
            type(token_cap) is not int or not 16 <= token_cap <= 4096
        ):
            raise ProviderError("provider_configuration")
        self._managed_responses = {}
        self._tool_names = frozenset(tool.name for tool in tools)
        instructions = (_BACKEND_INSTRUCTIONS if not tools else
                        "Handle only synthetic lab requests. Use the approved functions as needed. "
                        "Never request customer data. Follow the function descriptions for completion and handoff.")
        return {
            "type": "responses",
            "responses": {
                "model": backend_model,
                "instructions": instructions,
                "max_output_tokens": token_cap,
                "reasoning": {"effort": effort},
                "tools": function_tools(tools),
                "tool_choice": "auto" if tools else "none",
                "parallel_tool_calls": False,
            },
        }

    async def send_audio(self, pcmu: bytes) -> None:
        if pcmu:
            await self._send({"type": "session.input_audio.append", "audio": audio_text(pcmu)})

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        response_id = self._waiting_for_tools
        calls = self._calls.get(response_id, {})
        call = calls.get(call_id)
        if call is None or call.name != name or not isinstance(result, dict):
            raise ProviderError("provider_protocol")
        if self._continuations >= _MAX_DELEGATIONS:
            raise ProviderError("provider_rejected")
        output = {"type": "response.item.create", "item": {
            "type": "function_call_output", "call_id": call_id, "output": json_text(result, MAX_TOOL_BYTES),
        }}
        if len(calls) == 1:
            self._continuation = self._response_ids[response_id]
            self._continuations += 1
            await self._send(output, {"type": "response.create"})
            self._waiting_for_tools = None
            del self._calls[response_id]
        else:
            await self._send(output)
            del calls[call_id]

    async def interrupt(self, played_ms: int) -> None:
        # Primary WebSockets do not expose a history truncation command.
        return None

    def _usage(self, event: dict) -> Usage | None:
        seconds = object_or_empty(event.get("usage")).get("seconds")
        if type(seconds) not in (int, float) or not 0 <= seconds <= 2**53 or not math.isfinite(seconds):
            return None
        if seconds <= self._voice_seconds:
            return None
        delta = seconds - self._voice_seconds
        self._voice_seconds = seconds
        return Usage({"TOTAL_VOICE_SECONDS": delta})

    def _track_delegation(self, event: dict) -> None:
        delegation = object_or_empty(event.get("delegation"))
        if self._managed_responses is None or delegation.get("target") != "responses":
            raise ProviderError("provider_protocol")
        delegation_id = identifier(delegation.get("id"))
        response_id = identifier(delegation.get("response_id"))
        self._register_delegation(delegation_id, response_id)

    def _register_delegation(self, delegation_id: str, response_id: str) -> None:
        assert self._managed_responses is not None
        existing = self._managed_responses.get(delegation_id)
        if existing == response_id:
            return
        if existing is not None or response_id in self._managed_responses.values():
            raise ProviderError("provider_protocol")
        if len(self._managed_responses) >= _MAX_DELEGATIONS:
            raise ProviderError("provider_rejected")
        self._managed_responses[delegation_id] = response_id
        self._response_ids[response_id] = delegation_id

    def _correlate(self, envelope: dict, response_id: str) -> str:
        delegation_id = self._response_ids.get(response_id)
        if delegation_id is None or envelope.get("delegation_id") not in (None, delegation_id):
            raise ProviderError("provider_protocol")
        return delegation_id

    def _backend_usage(self, envelope: dict) -> Usage | None:
        if self._managed_responses is None:
            raise ProviderError("provider_protocol")
        event = object_or_empty(envelope.get("event"))
        event_type = event.get("type")
        if event_type in ("error", "response.failed"):
            raise ProviderError("provider_rejected")
        if event_type not in ("response.completed", "response.incomplete"):
            return None
        response = object_or_empty(event.get("response"))
        response_id = identifier(response.get("id"))
        self._correlate(envelope, response_id)
        if response_id in self._metered_responses:
            return None
        self._metered_responses.add(response_id)
        usage = object_or_empty(response.get("usage"))
        counts = {
            "TOTAL_INPUT_TEXT_TOKENS": usage.get("input_tokens"),
            "TOTAL_INPUT_CACHED_TEXT_TOKENS": object_or_empty(usage.get("input_tokens_details")).get("cached_tokens"),
            "TOTAL_OUTPUT_TEXT_TOKENS": usage.get("output_tokens"),
        }
        counters = {field: count for field, count in counts.items() if type(count) is int and 0 <= count <= 2**53}
        return Usage(counters) if counters else None

    def _backend_events(self, envelope: dict) -> tuple[Usage | ToolCall, ...]:
        if self._managed_responses is None:
            raise ProviderError("provider_protocol")
        event = object_or_empty(envelope.get("event"))
        event_type = event.get("type")
        response = object_or_empty(event.get("response"))
        if event_type == "response.created":
            response_id = identifier(response.get("id"))
            if response_id not in self._response_ids:
                binding = envelope.get("delegation_id")
                if self._continuation is not None and binding in (None, self._continuation):
                    self._response_ids[response_id], self._continuation = self._continuation, None
                else:
                    self._register_delegation(identifier(binding), response_id)
            self._correlate(envelope, response_id)
        elif event_type == "response.output_item.done":
            item = object_or_empty(event.get("item"))
            if item.get("type") == "function_call":
                response_id = identifier(event.get("response_id"))
                self._correlate(envelope, response_id)
                call_id, name = identifier(item.get("call_id")), identifier(item.get("name"))
                if (name not in self._tool_names or call_id in self._seen_calls
                    or response_id in self._metered_responses or len(self._seen_calls) >= 16):
                    raise ProviderError("provider_protocol")
                call = ToolCall(call_id, name, json_object(item.get("arguments"), MAX_TOOL_BYTES))
                self._seen_calls.add(call_id)
                self._calls.setdefault(response_id, {})[call_id] = call
        usage = self._backend_usage(envelope)
        emitted: tuple[Usage | ToolCall, ...] = (usage,) if usage is not None else ()
        if event_type in ("response.completed", "response.incomplete"):
            response_id = response.get("id")
            if self._calls.get(response_id) and self._waiting_for_tools != response_id:
                if self._continuations >= _MAX_DELEGATIONS:
                    raise ProviderError("provider_rejected")
                if event_type != "response.completed" or self._waiting_for_tools is not None or self._continuation is not None:
                    raise ProviderError("provider_protocol")
                self._waiting_for_tools = response_id
                return emitted + tuple(self._calls[response_id].values())
        return emitted

    async def events(self) -> AsyncIterator[Audio | ToolCall | Usage]:
        while not self._closing:
            async with self._read_lock:
                if self._finalized:
                    return
                event = await self._receive()
                event_type = event.get("type")
                if not isinstance(event_type, str):
                    raise ProviderError("provider_protocol")
                if event_type == "session.closed":
                    self._finalized = True
            if event_type == "session.output_audio.delta" and not self._finalizing:
                pcmu = audio_data(event.get("delta"))
                if pcmu:
                    yield Audio(pcmu)
            elif event_type == "session.delegation.created":
                self._track_delegation(event)
            elif event_type == "response.event":
                for output in self._backend_events(event):
                    yield output
            elif event_type in ("session.usage.updated", "session.closed"):
                usage = self._usage(event)
                if usage is not None:
                    yield usage
                if event_type == "session.closed":
                    if not self._finalizing:
                        raise ProviderError("provider_unavailable")
                    return

    async def close(self) -> None:
        if self._ready and not self._finalizing and not self._finalized and self._socket is not None:
            self._finalizing = True
            try:
                async with asyncio.timeout(self._close_timeout):
                    await self._send({"type": "session.close"})
                    async with self._read_lock:
                        if not self._finalized:
                            await self._expect("session.closed")
                            self._finalized = True
            except (TimeoutError, ProviderError):
                pass
            finally:
                await super().close()
        else:
            await super().close()
