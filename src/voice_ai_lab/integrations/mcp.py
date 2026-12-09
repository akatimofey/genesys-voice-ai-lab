"""MCP tools over Streamable HTTP, with explicit version and destination policy."""

import asyncio
import base64
import ipaddress
import json
import re
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from .http import ExactEndpointTransport, client, content_type, json_bytes, sse_messages
from .policy import (
    BEARER,
    OPERATION_SECONDS,
    ToolError,
    ToolPolicy,
    list_value,
    load_secret,
    match_string,
    object_value,
    parse_object,
)

_CURRENT = "2026-07-28"
_LEGACY = "2025-11-25"
_CLIENT_INFO = {"name": "genesys-voice-ai-lab", "version": "0.1.0-alpha.1"}
_HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"(?:{_HOST_LABEL}\.)+[a-z][a-z0-9-]{{1,62}}")
_PATH = re.compile(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]{1,64}")
_REMOTE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_HEADER_SUFFIX = re.compile(r"[A-Za-z0-9-]{1,32}")
_SESSION_ID = re.compile(r"[!-~]{1,128}")


@dataclass(frozen=True)
class McpTool:
    remote_name: str
    policy: ToolPolicy
    param_headers: tuple[tuple[str, tuple[str, ...]], ...]


def _endpoint(config: dict) -> tuple[httpx.URL, str]:
    reason = "invalid_mcp_endpoint"
    raw = config.get("endpoint")
    if not isinstance(raw, str) or not raw.isascii() or not 1 <= len(raw) <= 512:
        raise ToolError(reason)
    if any(ord(char) <= 32 or ord(char) >= 127 for char in raw):
        raise ToolError(reason)
    try:
        url = urlsplit(raw)
        port = url.port
    except ValueError:
        raise ToolError(reason) from None
    if not _PATH.fullmatch(url.path) or not url.hostname:
        raise ToolError(reason)
    synthetic = config.get("local_synthetic", False)
    if type(synthetic) is not bool:
        raise ToolError(reason)
    if synthetic:
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or not port
            or port < 1024
            or raw != f"http://127.0.0.1:{port}{url.path}"
            or "pinned_ip" in config
            or {"token_env", "token_file"} & config.keys()
        ):
            raise ToolError(reason)
        return httpx.URL(raw), "127.0.0.1"
    if not _DOMAIN.fullmatch(url.hostname) or raw != f"https://{url.hostname}{url.path}":
        raise ToolError(reason)
    if len(url.hostname) > 253:
        raise ToolError(reason)
    pin = config.get("pinned_ip")
    if not isinstance(pin, str):
        raise ToolError(reason)
    try:
        address = ipaddress.IPv4Address(pin)
    except ipaddress.AddressValueError:
        raise ToolError(reason) from None
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise ToolError(reason)
    return httpx.URL(raw), str(address)


def _header_paths(
    schema: dict, parent: tuple[str, ...] = ()
) -> Iterator[tuple[str, tuple[str, ...]]]:
    if "x-mcp-header" in schema:
        suffix = match_string(schema["x-mcp-header"], _HEADER_SUFFIX, "invalid_tool_schema")
        yield suffix.lower(), parent
    for key, child in schema.get("properties", {}).items():
        yield from _header_paths(child, (*parent, key))


def _header_value(value: str) -> str:
    visible = value and value == value.strip(" \t") and all(
        char == "\t" or 32 <= ord(char) <= 126 for char in value
    )
    if visible and not (value.startswith("=?base64?") and value.endswith("?=")):
        return value
    return f"=?base64?{base64.b64encode(value.encode('utf-8')).decode('ascii')}?="


def _call_headers(tool: McpTool, arguments: dict) -> dict[str, str]:
    headers = {"Mcp-Name": tool.remote_name}
    for suffix, path in tool.param_headers:
        value: Any = arguments
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if value is None:
            continue
        if type(value) is int and abs(value) >= 2**53:
            raise ToolError("invalid_tool_arguments")
        if type(value) is float:
            if not value.is_integer() or abs(value) >= 2**53:
                raise ToolError("invalid_tool_arguments")
            value = int(value)
        text = str(value).lower() if isinstance(value, bool) else str(value)
        headers[f"Mcp-Param-{suffix}"] = _header_value(text)
    return headers


def _schema_for_compare(node: Any) -> Any:
    if not isinstance(node, dict):
        return node
    result = {
        key: value
        for key, value in node.items()
        if key not in {"description", "title"}
    }
    if result.get("$schema") == "https://json-schema.org/draft/2020-12/schema":
        del result["$schema"]
    if isinstance(result.get("properties"), dict):
        result["properties"] = {
            key: _schema_for_compare(value) for key, value in result["properties"].items()
        }
    if "items" in result:
        result["items"] = _schema_for_compare(result["items"])
    required = result.get("required")
    if isinstance(required, list) and all(isinstance(item, str) for item in required):
        result["required"] = sorted(required)
    return result


def _canonical_schema(schema: Any) -> str:
    try:
        return json.dumps(_schema_for_compare(schema), sort_keys=True, allow_nan=False)
    except (ValueError, RecursionError):
        raise ToolError("invalid_tool_schema") from None


class McpServer:
    def __init__(
        self,
        config: dict,
        environ: Mapping[str, str],
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        reason = "invalid_tool_config"
        if config.keys() - {"endpoint", "pinned_ip", "local_synthetic", "token_env", "token_file", "protocol", "tools"}:
            raise ToolError(reason)
        self._url, self._pin = _endpoint(config)
        self._transport = transport
        self._protocol = config.get("protocol", _CURRENT)
        if self._protocol not in (_CURRENT, _LEGACY):
            raise ToolError(reason)
        self._authorization = {}
        if {"token_env", "token_file"} & config.keys():
            token = match_string(
                load_secret(config, "token", environ), BEARER, "tool_credential_unavailable"
            )
            self._authorization = {"Authorization": f"Bearer {token}"}
        self.tools = tuple(self._parse_tools(config))
        if len({tool.remote_name for tool in self.tools}) != len(self.tools):
            raise ToolError(reason)

    def _parse_tools(self, config: dict):
        reason = "invalid_tool_config"
        entries = list_value(config.get("tools"), 16, reason)
        if not entries:
            raise ToolError(reason)
        for entry in entries:
            entry = object_value(entry, reason)
            if entry.keys() - {
                "name", "remote_name", "description", "parameters", "result_fields", "approval"
            }:
                raise ToolError(reason)
            approval = entry.get("approval")
            if approval == "manual":
                continue
            if approval != "automatic":
                raise ToolError(reason)
            remote_name = match_string(entry.get("remote_name"), _REMOTE_NAME, reason)
            policy = ToolPolicy.from_config(entry, allow_headers=self._protocol == _CURRENT)
            headers = tuple(_header_paths(policy.parameters))
            if len(headers) > 8 or len({key for key, _ in headers}) != len(headers):
                raise ToolError("invalid_tool_schema")
            yield McpTool(remote_name, policy, headers)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator["_McpConnection"]:
        transport = ExactEndpointTransport(self._url, self._pin, self._transport)
        try:
            async with asyncio.timeout(OPERATION_SECONDS), client(transport) as http:
                connection = _McpConnection(http, self._url, self._protocol, self._authorization)
                try:
                    if self._protocol == _LEGACY:
                        await connection.initialize()
                    yield connection
                finally:
                    await connection.end_session()
        except (TimeoutError, httpx.TimeoutException):
            raise ToolError("tool_timeout") from None
        except httpx.HTTPError:
            raise ToolError("tool_transport_failed") from None

    async def discover(self) -> None:
        expected = {tool.remote_name: tool for tool in self.tools}
        if not expected:
            return
        found: set[str] = set()
        seen_cursors: set[str] = set()
        params: dict = {}
        async with self._connection() as connection:
            for _ in range(4):
                result = await connection.request("tools/list", params)
                listed = list_value(result.get("tools"), 64, "invalid_tool_response")
                for entry in listed:
                    entry = object_value(entry, "invalid_tool_response")
                    name = entry.get("name")
                    if isinstance(name, str) and name in expected:
                        tool = expected[name]
                        if name in found or _canonical_schema(
                            entry.get("inputSchema")
                        ) != _canonical_schema(tool.policy.parameters):
                            raise ToolError("mcp_tool_schema_mismatch")
                        found.add(name)
                next_cursor = result.get("nextCursor")
                if next_cursor is None:
                    break
                if not isinstance(next_cursor, str) or not 1 <= len(next_cursor) <= 512:
                    raise ToolError("invalid_tool_response")
                if next_cursor in seen_cursors:
                    raise ToolError("invalid_tool_response")
                seen_cursors.add(next_cursor)
                params = {"cursor": next_cursor}
            else:
                raise ToolError("mcp_discovery_limit")
        if found != expected.keys():
            raise ToolError("mcp_approved_tool_missing")

    async def execute(self, tool: McpTool, arguments: dict) -> dict:
        params = {"name": tool.remote_name, "arguments": arguments}
        headers = _call_headers(tool, arguments) if self._protocol == _CURRENT else {}
        async with self._connection() as connection:
            result = await connection.request("tools/call", params, extra_headers=headers)
        if result.get("isError", False) is not False:
            raise ToolError("tool_execution_failed")
        payload = result.get("structuredContent")
        if "structuredContent" not in result:
            content = list_value(result.get("content"), 1, "invalid_tool_response")
            if len(content) != 1 or not isinstance(content[0], dict):
                raise ToolError("invalid_tool_response")
            block = content[0]
            if block.get("type") != "text" or not isinstance(block.get("text"), str):
                raise ToolError("invalid_tool_response")
            payload = parse_object(block["text"])
        return tool.policy.project(payload)


class _McpConnection:
    def __init__(
        self, http: httpx.AsyncClient, url: httpx.URL, protocol: str, authorization: dict
    ) -> None:
        self._http = http
        self._url = url
        self._protocol = protocol
        self._headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": protocol,
            **authorization,
        }
        self._next_id = 1

    async def initialize(self) -> None:
        params = {
            "protocolVersion": self._protocol,
            "clientInfo": _CLIENT_INFO,
            "capabilities": {},
        }
        result = await self.request("initialize", params)
        capabilities = object_value(result.get("capabilities"), "invalid_tool_response")
        if result.get("protocolVersion") != self._protocol or not isinstance(
            capabilities.get("tools"), dict
        ):
            raise ToolError("mcp_protocol_mismatch")
        async with self._http.stream(
            "POST",
            self._url,
            headers=self._headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        ) as response:
            self._http.cookies.clear()
            if response.status_code != 202:
                raise ToolError("mcp_protocol_mismatch")

    async def end_session(self) -> None:
        if "Mcp-Session-Id" in self._headers:
            with suppress(TimeoutError, httpx.HTTPError):
                async with asyncio.timeout(0.2), self._http.stream(
                    "DELETE", self._url, headers=self._headers
                ):
                    pass

    async def request(
        self, method: str, params: dict, *, extra_headers: dict | None = None
    ) -> dict:
        request_id = self._next_id
        self._next_id += 1
        headers = {**self._headers, **(extra_headers or {})}
        if self._protocol == _CURRENT:
            headers["Mcp-Method"] = method
            params = {
                **params,
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": self._protocol,
                    "io.modelcontextprotocol/clientInfo": _CLIENT_INFO,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
            }
        request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        async with self._http.stream("POST", self._url, headers=headers, json=request) as response:
            self._http.cookies.clear()
            if response.status_code != 200:
                raise ToolError("mcp_request_failed")
            if method == "initialize":
                session_ids = response.headers.get_list("mcp-session-id")
                if len(session_ids) > 1:
                    raise ToolError("mcp_protocol_mismatch")
                if session_ids:
                    self._headers["Mcp-Session-Id"] = match_string(
                        session_ids[0], _SESSION_ID, "mcp_protocol_mismatch"
                    )
            if content_type(response) == "text/event-stream":
                async for message in sse_messages(response):
                    payload = parse_object(message)
                    if "id" in payload:
                        return self._result(payload, request_id)
                    if (
                        payload.get("jsonrpc") != "2.0"
                        or not isinstance(payload.get("method"), str)
                        or not payload["method"].startswith("notifications/")
                    ):
                        raise ToolError("mcp_protocol_mismatch")
                raise ToolError("invalid_tool_response")
            return self._result(parse_object(await json_bytes(response)), request_id)

    def _result(self, payload: dict, request_id: int) -> dict:
        if (
            payload.get("jsonrpc") != "2.0"
            or type(payload.get("id")) is not int
            or payload["id"] != request_id
        ):
            raise ToolError("mcp_protocol_mismatch")
        if "error" in payload:
            raise ToolError("mcp_request_failed")
        result = object_value(payload.get("result"), "invalid_tool_response")
        if self._protocol == _CURRENT and result.get("resultType") != "complete":
            raise ToolError("mcp_result_unsupported")
        return result
