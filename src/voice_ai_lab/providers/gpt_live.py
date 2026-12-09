"""GPT-Live primary WebSocket with native PCMU and optional managed reasoning."""

import asyncio
import math
from collections.abc import AsyncIterator

from ..contracts import Audio, ProviderConfig, ProviderError, ToolSpec, Usage
from ._transport import (
    SocketProvider, audio_data, audio_text, auth_header, identifier, object_or_empty, voice_instructions,
)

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
        self._metered_responses: set[str] = set()

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        if tools or config.model not in SUPPORTED_MODELS or config.turn_detection not in {"native", "server_vad"}:
            raise ProviderError("provider_configuration")
        instructions = voice_instructions(config)
        delegation = self._delegation(config)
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

    def _delegation(self, config: ProviderConfig) -> dict:
        backend_model = config.options.get("gpt_live_backend_model")
        effort = config.options.get("gpt_live_reasoning_effort", "low")
        if backend_model is None:
            if "gpt_live_reasoning_effort" in config.options:
                raise ProviderError("provider_configuration")
            return {"type": "client"}
        token_cap = 256 if config.max_output_tokens is None else config.max_output_tokens
        if backend_model != _BACKEND_MODEL or effort not in ("none", "low") or (
            type(token_cap) is not int or not 16 <= token_cap <= 4096
        ):
            raise ProviderError("provider_configuration")
        self._managed_responses = {}
        return {
            "type": "responses",
            "responses": {
                "model": backend_model,
                "instructions": _BACKEND_INSTRUCTIONS,
                "max_output_tokens": token_cap,
                "reasoning": {"effort": effort},
                "tools": [],
                "tool_choice": "none",
                "parallel_tool_calls": False,
            },
        }

    async def send_audio(self, pcmu: bytes) -> None:
        if pcmu:
            await self._send({"type": "session.input_audio.append", "audio": audio_text(pcmu)})

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        raise ProviderError("provider_configuration")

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
        existing = self._managed_responses.get(delegation_id)
        if existing == response_id:
            return
        if existing is not None or response_id in self._managed_responses.values():
            raise ProviderError("provider_protocol")
        if len(self._managed_responses) >= _MAX_DELEGATIONS:
            raise ProviderError("provider_rejected")
        self._managed_responses[delegation_id] = response_id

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
        delegation_id = envelope.get("delegation_id")
        if delegation_id is None:
            known = response_id in self._managed_responses.values()
        else:
            known = self._managed_responses.get(identifier(delegation_id)) == response_id
        if not known:
            raise ProviderError("provider_protocol")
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

    async def events(self) -> AsyncIterator[Audio | Usage]:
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
                usage = self._backend_usage(event)
                if usage is not None:
                    yield usage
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
