"""Bounded HTTP helpers and the MCP connection pin."""

import re
from collections.abc import AsyncIterator

import httpx

from .policy import OPERATION_SECONDS, RESPONSE_BYTES, ToolError

_LINE_END = re.compile(rb"\r\n|\r|\n")


class ExactEndpointTransport(httpx.AsyncBaseTransport):
    """Keep the original TLS name and request authority while dialing a pinned IP."""

    def __init__(
        self, endpoint: httpx.URL, ip: str, transport: httpx.AsyncBaseTransport | None
    ) -> None:
        self._endpoint = endpoint
        self._ip = ip
        self._transport = transport or httpx.AsyncHTTPTransport(
            trust_env=False, retries=0, limits=httpx.Limits(max_connections=1)
        )
        self._owns_transport = transport is None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url != self._endpoint or request.method not in {"POST", "DELETE"}:
            raise ToolError("tool_egress_denied")
        # httpcore uses this extension for SNI and certificate hostname verification.
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=self._ip),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": self._endpoint.host},
        )
        return await self._transport.handle_async_request(pinned)

    async def aclose(self) -> None:
        if self._owns_transport:
            await self._transport.aclose()


class BorrowedTransport(httpx.AsyncBaseTransport):
    """Let one test transport capture requests across short-lived clients."""

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self._transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._transport.handle_async_request(request)


def client(transport: httpx.AsyncBaseTransport | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(OPERATION_SECONDS),
        headers={"Accept-Encoding": "identity"},
        limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
    )


def content_type(response: httpx.Response) -> str:
    return response.headers.get("content-type", "").split(";", 1)[0].strip().lower()


async def limited_bytes(
    response: httpx.Response, maximum: int = RESPONSE_BYTES
) -> AsyncIterator[bytes]:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ToolError("invalid_tool_response")
    length = response.headers.get("content-length")
    if length is not None and (
        not length.isascii() or not length.isdigit() or len(length) > 10 or int(length) > maximum
    ):
        raise ToolError("tool_response_too_large")
    used = 0
    async for chunk in response.aiter_bytes():
        used += len(chunk)
        if used > maximum:
            raise ToolError("tool_response_too_large")
        yield chunk


async def json_bytes(response: httpx.Response, maximum: int = RESPONSE_BYTES) -> bytes:
    if content_type(response) != "application/json":
        raise ToolError("invalid_tool_response")
    return b"".join([chunk async for chunk in limited_bytes(response, maximum)])


async def sse_messages(response: httpx.Response) -> AsyncIterator[bytes]:
    pending = b""
    data: list[bytes] = []
    skip_lf = False
    first_line = True
    async for chunk in limited_bytes(response):
        if not chunk:
            continue
        if skip_lf:
            chunk = chunk.removeprefix(b"\n")
        skip_lf = chunk.endswith(b"\r")
        pending += chunk
        start = 0
        for line_end in _LINE_END.finditer(pending):
            line = pending[start : line_end.start()]
            start = line_end.end()
            if first_line:
                line = line.removeprefix(b"\xef\xbb\xbf")
                first_line = False
            if not line and data:
                yield b"\n".join(data)
                data.clear()
            elif line == b"data":
                data.append(b"")
            elif line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
        pending = pending[start:]
