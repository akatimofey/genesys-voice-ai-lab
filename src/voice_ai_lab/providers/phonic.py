"""Phonic conversations WebSocket with native telephony audio and local tools."""

import asyncio
import re
from collections.abc import AsyncIterator
from urllib.parse import urlencode

from ..contracts import Audio, Completed, ProviderConfig, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone
from . import provider_family
from ._transport import (
    MAX_TOOL_BYTES, SocketClosed, SocketProvider, audio_data, audio_text, auth_header, identifier,
    json_text, voice_instructions,
)

URL = "wss://api.phonic.ai/v1/sts/ws"
SUPPORTED_MODELS = frozenset({"phonic-1.1"})
AGENT_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
TURN_TAKING = {"eager", "standard", "relaxed", "measured", "patient", "very_patient"}


class PhonicProvider(SocketProvider):
    def __init__(self, **transport_options) -> None:
        super().__init__(**transport_options)
        self._tools: frozenset[str] = frozenset()
        self._pending: dict[str, str] = {}
        self._headers: dict[str, str] = {}
        self._conversation: str | None = None
        self._resume_enabled = False
        self._resuming = False
        self._resumed = False
        self._playing_interrupted = False
        self._ended = False

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        agent = config.options.get("phonic_agent", "")
        if (provider_family(config.vendor, config.model) != "phonic" or config.turn_detection != "native"
            or not isinstance(agent, str) or not AGENT_SLUG.fullmatch(agent)):
            raise ProviderError("provider_configuration")
        self._tools = frozenset(tool.name for tool in tools)
        self._resume_enabled = config.options.get("phonic_resume") is True
        self._headers = auth_header(config.api_key)
        session = {
            "type": "config", "agent": agent, "model": config.model, "voice_id": config.voice,
            "additional_voice_ids": [], "system_prompt": voice_instructions(config),
            "default_language": config.language.split("-")[0], "additional_languages": [],
            "input_modality": "speech", "output_modality": "speech",
            "input_format": "mulaw_8000", "output_format": "mulaw_8000", "detect_voicemail_tone": False,
            "mcp_servers": [],
            "tools": [
                {"type": "custom_websocket", "tool_schema": {
                    "type": "function", "name": tool.name, "description": tool.description,
                    "parameters": tool.parameters,
                }, "tool_call_output_timeout_ms": 6500} for tool in tools
            ],
        }
        for option in ("turn_taking", "intelligence_level"):
            if f"phonic_{option}" in config.options:
                session[option] = config.options[f"phonic_{option}"]
        session.update(config.options.get("vad", {}))
        await self._connect(URL, self._headers)
        await self._send(session)
        while True:
            event = await self._receive()
            if event.get("type") == "ready_to_start_conversation":
                return
            if event.get("type") == "conversation_created":
                self._conversation = identifier(event.get("conversation_id"))

    def _can_resume(self, error: SocketClosed) -> bool:
        return bool(error.recoverable and self._resume_enabled and self._conversation and not self._pending
                    and not self._resumed and not self._closing)

    async def _resume(self) -> None:
        self._resuming = self._resumed = True
        try:
            async with asyncio.timeout(self._startup_timeout):
                await self._close_socket()
                query = urlencode({"reconnect_conv_id": self._conversation})
                await self._connect(f"{URL}?{query}", self._headers)
                await self._expect("conversation_reconnected")
            self._playing_interrupted = False
        except TimeoutError:
            raise ProviderError("provider_timeout") from None
        finally:
            self._resuming = False

    async def send_audio(self, pcmu: bytes) -> None:
        if not pcmu or self._resuming:
            return
        try:
            await self._send({"type": "audio_chunk", "audio": audio_text(pcmu)})
        except SocketClosed as error:
            if not (self._can_resume(error) or self._resuming):
                raise

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        if self._pending.get(call_id) != name or not isinstance(result, dict):
            raise ProviderError("provider_protocol")
        message = {"type": "tool_call_output", "tool_call_id": call_id, "output": result}
        json_text(message, MAX_TOOL_BYTES)
        await self._send(message)
        del self._pending[call_id]

    async def interrupt(self, played_ms: int) -> None:
        # Native VAD interrupts generation. The bridge drops queued playback on SpeechStarted.
        return None

    async def farewell(self, text: str) -> bool:
        if self._ended:
            return False
        for call_id, name in tuple(self._pending.items()):
            if name in ("complete_call", "request_human"):
                await self.tool_result(call_id, name, {"status": "completed"})
        await self._send({"type": "say", "text": text, "interruptible": True})
        return True

    async def events(self) -> AsyncIterator[Audio | Completed | SpeechStarted | ToolCall | TurnDone]:
        while not self._closing:
            try:
                event = await self._receive()
            except SocketClosed as error:
                if not self._can_resume(error):
                    raise
                await self._resume()
                yield TurnDone()
                continue
            match event.get("type"):
                case "conversation_created":
                    self._conversation = identifier(event.get("conversation_id"))
                case "user_started_speaking":
                    self._playing_interrupted = True
                    yield SpeechStarted()
                case "assistant_started_speaking":
                    self._playing_interrupted = False
                case "audio_chunk" if not self._playing_interrupted:
                    pcmu = audio_data(event.get("audio"))
                    if pcmu:
                        yield Audio(pcmu)
                case "assistant_finished_speaking":
                    yield TurnDone()
                case "tool_call":
                    call_id, name = identifier(event.get("tool_call_id")), identifier(event.get("tool_name"))
                    args = event.get("parameters")
                    if name not in self._tools or call_id in self._pending or len(self._pending) >= 16 or not isinstance(args, dict):
                        raise ProviderError("provider_protocol")
                    json_text(args, MAX_TOOL_BYTES)
                    self._pending[call_id] = name
                    yield ToolCall(call_id, name, args)
                case "tool_call_interrupted":
                    self._pending.pop(identifier(event.get("tool_call_id")), None)
                case "assistant_ended_conversation":
                    self._ended = True
                    yield Completed()
                    return
                case kind if not isinstance(kind, str):
                    raise ProviderError("provider_protocol")
