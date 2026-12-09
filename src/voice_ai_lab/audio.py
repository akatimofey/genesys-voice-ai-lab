"""G.711 audio boundaries, stateful PCM resampling and paced playback."""

from __future__ import annotations

import asyncio
import base64
import binascii
from struct import iter_unpack, pack

import numpy as np
import soxr


PCMU_RATE = 8000
MAX_AUDIO_BYTES = 64_000


def _decode_sample(code: int) -> int:
    value = (~code) & 255
    magnitude = (((value & 15) << 3) + 132) << ((value >> 4) & 7)
    return 132 - magnitude if value & 128 else magnitude - 132


_PCMU_SAMPLES = tuple(pack("<h", _decode_sample(code)) for code in range(256))


def pcmu_to_pcm16(pcmu: bytes) -> bytes:
    return b"".join(_PCMU_SAMPLES[code] for code in pcmu)


def _encode_sample(sample: int) -> int:
    sign = 128 if sample < 0 else 0
    magnitude = min(abs(sample), 32635) + 132
    exponent = magnitude.bit_length() - 8
    mantissa = (magnitude >> (exponent + 3)) & 15
    return (~(sign | exponent << 4 | mantissa)) & 255


def pcm16_to_pcmu(pcm: bytes) -> bytes:
    if len(pcm) % 2:
        raise ValueError("invalid_pcm_length")
    return bytes(_encode_sample(sample) for (sample,) in iter_unpack("<h", pcm))


def encode_audio(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode_audio(text: str, max_bytes: int = MAX_AUDIO_BYTES) -> bytes:
    if not isinstance(text, str) or not text or len(text) > 4 * ((max_bytes + 2) // 3):
        raise ValueError("invalid_audio_encoding")
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("invalid_audio_encoding") from None
    if len(raw) > max_bytes:
        raise ValueError("audio_too_large")
    return raw


class StreamingResampler:
    def __init__(self, input_rate: int, output_rate: int):
        if input_rate not in (8000, 16000, 24000) or output_rate not in (8000, 16000, 24000):
            raise ValueError("unsupported_sample_rate")
        self.input_rate = input_rate
        self.output_rate = output_rate
        self._stream: soxr.ResampleStream | None = None
        self.reset()

    def reset(self) -> None:
        if self.input_rate != self.output_rate:
            self._stream = soxr.ResampleStream(self.input_rate, self.output_rate, 1, dtype="int16", quality="MQ")

    def process(self, data: bytes, *, last: bool = False) -> bytes:
        if len(data) % 2 or len(data) > MAX_AUDIO_BYTES:
            raise ValueError("invalid_pcm_length")
        if self._stream is None:
            return data
        result = self._stream.resample_chunk(np.frombuffer(data, dtype="<i2"), last=last)
        if last:
            self.reset()
        return result.astype("<i2", copy=False).tobytes()


class PlaybackBuffer:
    """Single-loop FIFO with a byte ceiling and 20 ms frames by default."""

    def __init__(self, max_bytes: int = 16_000, frame_bytes: int = 160):
        if not 0 < frame_bytes <= max_bytes <= MAX_AUDIO_BYTES or max_bytes % frame_bytes:
            raise ValueError("invalid_playback_limits")
        self.max_bytes = max_bytes
        self.frame_bytes = frame_bytes
        self._data = bytearray()
        self._ready = asyncio.Event()
        self._next_time: float | None = None
        self._played_bytes = 0

    @property
    def pending_bytes(self) -> int:
        return len(self._data)

    def push(self, pcmu: bytes) -> None:
        if not isinstance(pcmu, bytes) or not pcmu:
            raise ValueError("invalid_pcmu_frame")
        if len(self._data) + len(pcmu) > self.max_bytes:
            raise BufferError("playback_full")
        self._data.extend(pcmu)
        if len(self._data) >= self.frame_bytes:
            self._ready.set()

    def flush_tail(self) -> None:
        remaining = len(self._data) % self.frame_bytes
        if remaining:
            self.push(b"\xff" * (self.frame_bytes - remaining))

    def reset_turn(self) -> None:
        self._played_bytes = 0

    def clear(self) -> int:
        played = 1000 * self._played_bytes // PCMU_RATE
        self._data.clear()
        self._ready.clear()
        self._next_time = None
        self.reset_turn()
        return played

    def mark_sent(self, frame: bytes) -> None:
        self._played_bytes += len(frame)

    async def next_frame(self) -> bytes:
        loop = asyncio.get_running_loop()
        while True:
            await self._ready.wait()
            if self._next_time is not None:
                await asyncio.sleep(max(0, self._next_time - loop.time()))
            if len(self._data) < self.frame_bytes:
                self._ready.clear()
                continue
            data = bytes(self._data[:self.frame_bytes])
            del self._data[:self.frame_bytes]
            if len(self._data) < self.frame_bytes:
                self._ready.clear()
            self._next_time = loop.time() + self.frame_bytes / PCMU_RATE
            return data
