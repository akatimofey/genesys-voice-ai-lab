"""Deterministic local peer for a signed integration smoke test."""

import asyncio
from collections.abc import AsyncIterator

from .contracts import Audio, Completed, Provider, ProviderConfig, ProviderError, ProviderEvent, SpeechStarted, ToolSpec, TurnDone


class LocalFakeProvider(Provider):
    def __init__(self) -> None:
        self._events: asyncio.Queue[ProviderEvent | None] = asyncio.Queue(16)
        self._frames = 0

    async def start(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        self._frames = 0

    async def send_audio(self, pcmu: bytes) -> None:
        self._frames += 1
        if self._frames == 1:
            await self._events.put(Audio(pcmu))
            await self._events.put(TurnDone())
        if self._frames == 2:
            await self._events.put(SpeechStarted())
        if self._frames == 3:
            if pcmu[0] == 253:
                raise ProviderError("synthetic_provider_failure")
            await self._events.put(Completed(escalation_required=pcmu[0] == 254))

    async def events(self) -> AsyncIterator[ProviderEvent]:
        while (item := await self._events.get()) is not None:
            yield item

    async def tool_result(self, call_id: str, name: str, result: dict) -> None:
        return None

    async def interrupt(self, played_ms: int) -> None:
        return None

    async def close(self) -> None:
        if not self._events.full():
            self._events.put_nowait(None)
