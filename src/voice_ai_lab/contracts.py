"""Call-scoped interfaces. Audio crossing the adapter boundary is 8 kHz PCMU."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


USAGE_FIELDS = frozenset({
    "TOTAL_INPUT_TEXT_TOKENS", "TOTAL_INPUT_CACHED_TEXT_TOKENS",
    "TOTAL_INPUT_AUDIO_TOKENS", "TOTAL_INPUT_CACHED_AUDIO_TOKENS",
    "TOTAL_OUTPUT_TEXT_TOKENS", "TOTAL_OUTPUT_AUDIO_TOKENS", "TOTAL_VOICE_SECONDS",
})


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    vendor: str
    model: str
    voice: str
    api_key: str = field(repr=False)
    language: str = "en-US"
    instructions: str = field(default="", repr=False)
    max_output_tokens: int | None = None
    turn_detection: str = "server_vad"
    options: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Audio:
    pcmu: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class SpeechStarted:
    pass


@dataclass(frozen=True, slots=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any] = field(repr=False)


@dataclass(frozen=True, slots=True)
class Usage:
    counters: dict[str, int | float]


@dataclass(frozen=True, slots=True)
class TurnDone:
    pass


@dataclass(frozen=True, slots=True)
class Completed:
    escalation_required: bool = False


@dataclass(frozen=True, slots=True)
class Summary:
    text: str = field(repr=False)
    usage: dict[str, int | float] = field(default_factory=dict)


type ProviderEvent = Audio | SpeechStarted | ToolCall | Usage | TurnDone | Completed


class ProviderError(Exception):
    """A redacted, low-cardinality failure suitable for classification."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class Provider(ABC):
    @abstractmethod
    async def start(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None: ...

    @abstractmethod
    async def send_audio(self, pcmu: bytes) -> None: ...

    @abstractmethod
    def events(self) -> AsyncIterator[ProviderEvent]: ...

    @abstractmethod
    async def tool_result(self, call_id: str, name: str, result: dict) -> None: ...

    @abstractmethod
    async def interrupt(self, played_ms: int) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    async def farewell(self, text: str) -> bool:
        return False

    async def summarize(self) -> Summary | None:
        return None
