"""Gemini Developer API Live over the v1beta WebSocket."""

import asyncio
from collections.abc import AsyncIterator

from ..audio import MAX_AUDIO_BYTES as MAX_PCM_BYTES, StreamingResampler, pcm16_to_pcmu, pcmu_to_pcm16
from ..contracts import Audio, ProviderConfig, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone, Usage
from . import provider_family
from ._transport import (
    MAX_AUDIO_BYTES,
    MAX_TOOL_BYTES,
    SocketClosed,
    SocketProvider,
    audio_data,
    audio_text,
    auth_header,
    identifier,
    json_text,
    object_or_empty,
    voice_instructions,
)

SUPPORTED_MODELS = frozenset({"gemini-4-live"})
_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)


def _modality_usage(metadata: object) -> dict[str, int]:
    counters = {}
    usage = object_or_empty(metadata)
    for field, prefix in (
        ("promptTokensDetails", "TOTAL_INPUT"),
        ("cacheTokensDetails", "TOTAL_INPUT_CACHED"),
        ("responseTokensDetails", "TOTAL_OUTPUT"),
    ):
        details = usage.get(field)
        if not isinstance(details, list):
            continue
        for detail in details:
            detail = object_or_empty(detail)
            modality, count = detail.get("modality"), detail.get("tokenCount")
            if modality in ("TEXT", "AUDIO") and type(count) is int and 0 <= count <= 2**53:
                counters[f"{prefix}_{modality}_TOKENS"] = count
    return counters


class GeminiLiveProvider(SocketProvider):
    allow_binary_json = True

    def __init__(self, **transport_options) -> None:
        super().__init__(**transport_options)
        self._tools: frozenset[str] = frozenset()
        self._pending_tools: dict[str, str] = {}
        self._resampler = StreamingResampler(24_000, 8_000)
        self._interrupted = False
        self._setup: dict = {}
        self._headers: dict[str, str] = {}
        self._resume_handle: str | None = None
        self._resuming = False
        self._resumed = False

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        if provider_family(config.vendor, config.model) != "gemini" or config.turn_detection not in {"native", "server_vad"}:
            raise ProviderError("provider_configuration")
        self._tools = frozenset(tool.name for tool in tools)
        generation_config = {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.voice}}},
        }
        if config.max_output_tokens is not None:
            generation_config["maxOutputTokens"] = config.max_output_tokens
        if "temperature" in config.options:
            generation_config["temperature"] = config.options["temperature"]
        setup = {
            "model": f"models/{config.model}",
            "generationConfig": generation_config,
            "realtimeInputConfig": {"activityHandling": "START_OF_ACTIVITY_INTERRUPTS"},
            "systemInstruction": {"parts": [{"text": voice_instructions(config)}]},
        }
        if config.options.get("vad"):
            setup["realtimeInputConfig"]["automaticActivityDetection"] = config.options["vad"]
        if config.options.get("gemini_resume") is True:
            setup["sessionResumption"] = {}
        if tools:
            setup["tools"] = [{
                "functionDeclarations": [
                    {"name": tool.name, "description": tool.description, "parametersJsonSchema": tool.parameters}
                    for tool in tools
                ],
            }]
        auth_header(config.api_key)
        self._headers = {"x-goog-api-key": config.api_key}
        self._setup = setup
        await self._connect_session(setup)

    async def _connect_session(self, setup: dict) -> None:
        await self._connect(_URL, self._headers)
        await self._send({"setup": setup})
        reply = await self._receive()
        if not isinstance(reply.get("setupComplete"), dict):
            raise ProviderError("provider_protocol")

    def _can_resume(self) -> bool:
        return bool(self._resume_handle and not self._pending_tools and not self._resumed and not self._closing)

    async def _resume(self) -> None:
        if not self._can_resume():
            raise ProviderError("provider_unavailable")
        self._resuming = self._resumed = True
        try:
            async with asyncio.timeout(self._startup_timeout):
                await self._close_socket()
                await self._connect_session({**self._setup, "sessionResumption": {"handle": self._resume_handle}})
            self._resampler.reset()
            self._interrupted = False
        except TimeoutError:
            raise ProviderError("provider_timeout") from None
        finally:
            self._resume_handle = None
            self._resuming = False

    async def send_audio(self, pcmu: bytes) -> None:
        if not isinstance(pcmu, bytes) or len(pcmu) > MAX_AUDIO_BYTES // 2:
            raise ProviderError("provider_protocol")
        if pcmu and not self._resuming:
            try:
                await self._send({
                    "realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=8000", "data": audio_text(pcmu_to_pcm16(pcmu))}},
                })
            except SocketClosed as error:
                if not (error.recoverable and (self._can_resume() or self._resuming)):
                    raise

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        if self._pending_tools.get(call_id) != name or not isinstance(result, dict):
            raise ProviderError("provider_protocol")
        message = {"toolResponse": {"functionResponses": [{"id": call_id, "name": name, "response": result}]}}
        json_text(message, MAX_TOOL_BYTES)
        del self._pending_tools[call_id]
        await self._send(message)

    async def interrupt(self, played_ms: int) -> None:
        self._resampler.reset()

    def _register_tools(self, raw_calls: object) -> list[ToolCall]:
        if not isinstance(raw_calls, list) or len(raw_calls) > 16:
            raise ProviderError("provider_protocol")
        calls = []
        for raw in raw_calls:
            call = object_or_empty(raw)
            name, call_id = identifier(call.get("name")), identifier(call.get("id"))
            if name not in self._tools or call_id in self._pending_tools or len(self._pending_tools) >= 16:
                raise ProviderError("provider_protocol")
            arguments = call.get("args", {})
            if not isinstance(arguments, dict):
                raise ProviderError("provider_protocol")
            json_text(arguments, MAX_TOOL_BYTES)
            self._pending_tools[call_id] = name
            calls.append(ToolCall(call_id, name, arguments))
        return calls

    def _audio_parts(self, model_turn: object) -> list[Audio]:
        parts = object_or_empty(model_turn).get("parts", [])
        if not isinstance(parts, list) or len(parts) > 32:
            raise ProviderError("provider_protocol")
        audio_frames = []
        for part in parts:
            inline_data = object_or_empty(object_or_empty(part).get("inlineData"))
            mime_type = inline_data.get("mimeType")
            if not isinstance(mime_type, str) or not mime_type.startswith("audio/"):
                continue
            if mime_type not in ("audio/pcm", "audio/pcm;rate=24000"):
                raise ProviderError("provider_protocol")
            pcm16 = audio_data(inline_data.get("data"))
            if len(pcm16) % 2 or len(pcm16) > MAX_PCM_BYTES:
                raise ProviderError("provider_protocol")
            pcmu = pcm16_to_pcmu(self._resampler.process(pcm16))
            if pcmu:
                audio_frames.append(Audio(pcmu))
        return audio_frames

    async def events(self) -> AsyncIterator[Audio | SpeechStarted | ToolCall | TurnDone | Usage]:
        while not self._closing:
            try:
                event = await self._receive()
            except SocketClosed as error:
                if not error.recoverable:
                    raise
                await self._resume()
                yield TurnDone()
                continue
            if "sessionResumptionUpdate" in event and "sessionResumption" in self._setup:
                update = object_or_empty(event["sessionResumptionUpdate"])
                handle = update.get("newHandle")
                self._resume_handle = handle if (
                    update.get("resumable") is True and not self._pending_tools
                    and isinstance(handle, str) and 0 < len(handle) <= 4096 and handle.isascii() and handle.isprintable()
                ) else None
            if "goAway" in event:
                await self._resume()
                yield TurnDone()
                continue
            content = object_or_empty(event.get("serverContent"))
            if content.get("interrupted") is True:
                if not self._interrupted:
                    self._interrupted = True
                    self._resampler.reset()
                    yield SpeechStarted()
            elif not self._interrupted:
                for frame in self._audio_parts(content.get("modelTurn")):
                    yield frame
            if "toolCallCancellation" in event:
                cancelled = object_or_empty(event["toolCallCancellation"]).get("ids")
                if not isinstance(cancelled, list) or len(cancelled) > 16:
                    raise ProviderError("provider_protocol")
                for call_id in cancelled:
                    self._pending_tools.pop(identifier(call_id), None)
            if "toolCall" in event:
                self._resume_handle = None
                for call in self._register_tools(object_or_empty(event["toolCall"]).get("functionCalls")):
                    yield call
            usage = _modality_usage(event.get("usageMetadata"))
            if usage:
                yield Usage(usage)
            if content.get("turnComplete") is True:
                if not self._interrupted:
                    tail = pcm16_to_pcmu(self._resampler.process(b"", last=True))
                    if tail:
                        yield Audio(tail)
                self._interrupted = False
                yield TurnDone()
