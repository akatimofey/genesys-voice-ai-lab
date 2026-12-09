"""Grok Voice using the documented server WebSocket extensions."""

import re
from urllib.parse import urlencode

from ..contracts import ProviderConfig, ProviderError, ToolCall, ToolSpec
from . import provider_family
from ._transport import auth_header, voice_instructions
from .openai_realtime import PCMU, OpenAIRealtimeProvider, function_tools, require_paired_format

SUPPORTED_MODELS = frozenset({"grok-voice-3.0"})
_DOMAIN = re.compile(
    r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?",
    re.ASCII | re.IGNORECASE,
)


def validate_web_search_domains(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 5:
        raise ProviderError("provider_configuration")
    if any(not isinstance(domain, str) or not _DOMAIN.fullmatch(domain) for domain in value):
        raise ProviderError("provider_configuration")
    return [domain.lower() for domain in value]


class GrokVoiceProvider(OpenAIRealtimeProvider):
    family = "grok"
    audio_events = frozenset({"response.output_audio.delta", "response.audio.delta"})

    def __init__(self, **transport_options) -> None:
        super().__init__(**transport_options)
        self._tool_events: list[dict] = []

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        if provider_family(config.vendor, config.model) != self.family or config.turn_detection != "server_vad":
            raise ProviderError("provider_configuration")
        query = {"model": config.model}
        if "grok_reasoning_effort" in config.options:
            effort = config.options["grok_reasoning_effort"]
            if effort not in ("high", "none"):
                raise ProviderError("provider_configuration")
            query["reasoning.effort"] = effort
        audio_input = {"format": PCMU}
        if "grok_keyterms" in config.options:
            terms = config.options["grok_keyterms"]
            if not isinstance(terms, str):
                raise ProviderError("provider_configuration")
            keyterms = [word.strip() for word in terms.split(",")]
            if len(keyterms) > 100 or any(not 1 <= len(word) <= 50 for word in keyterms):
                raise ProviderError("provider_configuration")
            audio_input["transcription"] = {"language_hint": config.language, "keyterms": keyterms}
        self._tools = frozenset(tool.name for tool in tools)
        session_tools = function_tools(tools)
        if "grok_web_search_domains" in config.options:
            domains = validate_web_search_domains(config.options["grok_web_search_domains"])
            session_tools.append({"type": "web_search", "allowed_domains": domains})
        session = {
            "instructions": voice_instructions(config),
            "voice": config.voice,
            "turn_detection": {"type": "server_vad"},
            "audio": {"input": audio_input, "output": {"format": PCMU}},
            "tools": session_tools,
            "resumption": {"enabled": False},
        }
        await self._connect(f"wss://api.x.ai/v1/realtime?{urlencode(query)}", auth_header(config.api_key))
        await self._send({"type": "session.update", "session": session})
        updated = await self._expect("session.updated")
        require_paired_format(updated.get("session"))

    def _observe_event(self, event_type: str, event: dict) -> None:
        if event_type == "response.function_call_arguments.done":
            if len(self._tool_events) >= 16:
                raise ProviderError("provider_protocol")
            self._tool_events.append({
                "type": "function_call",
                "response_id": event.get("response_id"),
                "call_id": event.get("call_id"),
                "name": event.get("name"),
                "arguments": event.get("arguments"),
            })

    def _completed_tools(self, response: dict) -> list[ToolCall]:
        received, self._tool_events = self._tool_events, []
        if response.get("status") not in ("completed", None):
            return []
        if received:
            response_id = response.get("id")
            if response_id is not None and any(call["response_id"] not in (response_id, None) for call in received):
                raise ProviderError("provider_protocol")
            return self._register_tools(received)
        return super()._completed_tools(response)

    async def farewell(self, text: str) -> bool:
        if not isinstance(text, str) or not 1 <= len(text) <= 256:
            raise ProviderError("provider_configuration")
        await self._send({
            "type": "conversation.item.create",
            "item": {
                "type": "force_message",
                "role": "assistant",
                "interruptible": True,
                "content": [{"type": "output_text", "text": text}],
            },
        })
        return True
