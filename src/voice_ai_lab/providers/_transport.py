"""Bounded JSON WebSocket transport for provider sessions."""

import asyncio
import base64
import binascii
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol

from websockets.exceptions import ConnectionClosed

from ..contracts import Provider, ProviderConfig, ProviderError, ToolSpec

MAX_MESSAGE_BYTES = 256 * 1024
MAX_AUDIO_BYTES = 64 * 1024
MAX_TOOL_BYTES = 8 * 1024
_DISCARD_LOGS = logging.Logger("voice_ai_lab.private_provider_transport", logging.CRITICAL + 1)


class Socket(Protocol):
    async def send(self, message: str) -> None: ...
    async def recv(self) -> str | bytes: ...
    async def close(self) -> None: ...


class SocketClosed(ProviderError):
    def __init__(self, error: ConnectionClosed) -> None:
        super().__init__("provider_unavailable")
        close = error.rcvd
        self.recoverable = close is None or close.code in (1006, 1012) or (
            close.code == 1001 and close.reason == "restarting"
        )


Connector = Callable[[str, Mapping[str, str]], Awaitable[Socket]]


async def connect_socket(url: str, headers: Mapping[str, str]) -> Socket:
    from websockets.asyncio.client import connect

    class DirectConnect(connect):
        def process_redirect(self, exc):
            # A redirect could forward authentication or change the allowed origin.
            return exc

    return await DirectConnect(
        url,
        additional_headers=headers,
        proxy=None,
        compression=None,
        open_timeout=5,
        close_timeout=1,
        ping_interval=20,
        ping_timeout=10,
        max_size=MAX_MESSAGE_BYTES,
        max_queue=8,
        write_limit=32 * 1024,
        logger=_DISCARD_LOGS,
    )


def _reject_constant(_value: str) -> None:
    raise ValueError


def json_object(raw: object, max_bytes: int = MAX_MESSAGE_BYTES) -> dict[str, Any]:
    try:
        if not isinstance(raw, (str, bytes)) or len(raw) > max_bytes:
            raise ValueError
        if isinstance(raw, str) and len(raw.encode("utf-8")) > max_bytes:
            raise ValueError
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        value = json.loads(raw, parse_constant=_reject_constant)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, RecursionError):
        raise ProviderError("provider_protocol") from None


def json_text(value: dict, max_bytes: int = MAX_MESSAGE_BYTES) -> str:
    try:
        output = json.dumps(value, separators=(",", ":"), allow_nan=False)
        if len(output) > max_bytes:
            raise ValueError
        return output
    except (TypeError, ValueError, RecursionError):
        raise ProviderError("provider_protocol") from None


def audio_data(value: object) -> bytes:
    if not isinstance(value, str) or len(value) > 4 * ((MAX_AUDIO_BYTES + 2) // 3):
        raise ProviderError("provider_protocol")
    try:
        audio = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ProviderError("provider_protocol") from None
    if len(audio) > MAX_AUDIO_BYTES:
        raise ProviderError("provider_protocol")
    return audio


def audio_text(pcmu: bytes) -> str:
    if not isinstance(pcmu, bytes) or len(pcmu) > MAX_AUDIO_BYTES:
        raise ProviderError("provider_protocol")
    return base64.b64encode(pcmu).decode("ascii")


def identifier(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ProviderError("provider_protocol")
    return value


def object_or_empty(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def auth_header(secret: str) -> dict[str, str]:
    if not isinstance(secret, str) or not 1 <= len(secret) <= 4096:
        raise ProviderError("provider_configuration")
    if not secret.isascii() or not all(33 <= ord(character) <= 126 for character in secret):
        raise ProviderError("provider_configuration")
    return {"Authorization": f"Bearer {secret}"}


def voice_instructions(config: ProviderConfig) -> str:
    parts = [config.instructions, f"Use {config.language} for spoken replies."]
    agent_name = config.options.get("agent_name")
    company_name = config.options.get("company_name")
    if agent_name:
        parts.append(f"Your assistant name is {agent_name}.")
    if company_name:
        parts.append(f"Your company name is {company_name}.")
    return "\n".join(part for part in parts if part)


class SocketProvider(Provider):
    allow_binary_json = False

    def __init__(
        self,
        *,
        connector: Connector = connect_socket,
        startup_timeout: float = 6.0,
        write_timeout: float = 2.0,
        close_timeout: float = 1.5,
    ) -> None:
        self._connector = connector
        self._startup_timeout = startup_timeout
        self._write_timeout = write_timeout
        self._close_timeout = close_timeout
        self._socket: Socket | None = None
        self._started = False
        self._closing = False
        self._write_lock = asyncio.Lock()

    async def start(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        if self._started or self._closing:
            raise ProviderError("provider_protocol")
        self._started = True
        try:
            async with asyncio.timeout(self._startup_timeout):
                await self._initialize(config, tools)
        except asyncio.CancelledError:
            await self.close()
            raise
        except ProviderError:
            await self.close()
            raise
        except TimeoutError:
            await self.close()
            raise ProviderError("provider_timeout") from None
        except Exception:
            await self.close()
            raise ProviderError("provider_unavailable") from None

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        raise NotImplementedError

    async def _connect(self, url: str, headers: Mapping[str, str]) -> None:
        try:
            self._socket = await self._connector(url, headers)
        except TimeoutError:
            raise ProviderError("provider_timeout") from None
        except Exception:
            raise ProviderError("provider_unavailable") from None
        if self._closing:
            await self._close_socket()
            raise ProviderError("provider_unavailable")

    async def _send(self, *messages: dict) -> None:
        wire_messages = [json_text(message) for message in messages]
        try:
            async with asyncio.timeout(self._write_timeout), self._write_lock:
                socket = self._socket
                if socket is None or self._closing:
                    raise ProviderError("provider_unavailable")
                for message in wire_messages:
                    await socket.send(message)
        except ProviderError:
            raise
        except TimeoutError:
            raise ProviderError("provider_timeout") from None
        except ConnectionClosed as error:
            raise SocketClosed(error) from None
        except Exception:
            raise ProviderError("provider_unavailable") from None

    async def _receive(self) -> dict:
        socket = self._socket
        if socket is None:
            raise ProviderError("provider_unavailable")
        try:
            message = await socket.recv()
        except ConnectionClosed as error:
            raise SocketClosed(error) from None
        except Exception:
            raise ProviderError("provider_unavailable") from None
        if not self.allow_binary_json and isinstance(message, bytes):
            raise ProviderError("provider_protocol")
        event = json_object(message)
        if event.get("type") == "error" or "error" in event:
            raise ProviderError("provider_rejected")
        return event

    async def _expect(self, event_type: str) -> dict:
        while True:
            event = await self._receive()
            if event.get("type") == event_type:
                return event

    async def _close_socket(self) -> None:
        socket, self._socket = self._socket, None
        if socket is not None:
            try:
                async with asyncio.timeout(self._close_timeout):
                    await socket.close()
            except Exception:
                pass

    async def close(self) -> None:
        self._closing = True
        await self._close_socket()


def realtime_usage(raw_usage: object) -> dict[str, int]:
    usage = object_or_empty(raw_usage)
    input_details = object_or_empty(usage.get("input_token_details"))
    cached_details = object_or_empty(input_details.get("cached_tokens_details"))
    output_details = object_or_empty(usage.get("output_token_details"))
    fields = {
        "TOTAL_INPUT_TEXT_TOKENS": input_details.get("text_tokens"),
        "TOTAL_INPUT_AUDIO_TOKENS": input_details.get("audio_tokens"),
        "TOTAL_INPUT_CACHED_TEXT_TOKENS": cached_details.get("text_tokens"),
        "TOTAL_INPUT_CACHED_AUDIO_TOKENS": cached_details.get("audio_tokens"),
        "TOTAL_OUTPUT_TEXT_TOKENS": output_details.get("text_tokens"),
        "TOTAL_OUTPUT_AUDIO_TOKENS": output_details.get("audio_tokens"),
    }
    return {name: value for name, value in fields.items() if type(value) is int and 0 <= value <= 2**53}
