"""Optional, server-approved external tools for provider function calling."""

import asyncio
import os
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from functools import partial

import httpx

from ..contracts import ToolSpec
from .data_actions import DataActions
from .mcp import McpServer
from .policy import ToolError, ToolPolicy, list_value, object_value, section

__all__ = ["ToolError", "ToolRegistry", "build_registry"]
_RESERVED_ALIASES = {"complete_call", "request_human"}


@dataclass(frozen=True)
class _Binding:
    source: str
    policy: ToolPolicy
    execute: Callable[[dict], Awaitable[dict]]


class ToolRegistry:
    def __init__(self, bindings: list[_Binding]) -> None:
        self._bindings = {entry.policy.name: entry for entry in bindings}
        if (
            len(self._bindings) != len(bindings)
            or len(bindings) > 24
            or self._bindings.keys() & _RESERVED_ALIASES
        ):
            raise ToolError("invalid_tool_config")
        self._slots = asyncio.Semaphore(8)
        self._counts: Counter[str] = Counter()
        self._milliseconds: Counter[str] = Counter()

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(entry.policy.spec() for entry in self._bindings.values())

    @property
    def metrics(self) -> dict[str, dict[str, int]]:
        return {"counts": dict(self._counts), "duration_ms": dict(self._milliseconds)}

    async def invoke(self, name: str, args: dict) -> dict:
        if not isinstance(name, str) or name not in self._bindings:
            self._counts["denied"] += 1
            raise ToolError("tool_not_approved")
        binding = self._bindings[name]
        start = time.monotonic()
        try:
            binding.policy.validate(args)
            if self._slots.locked():
                raise ToolError("tool_capacity_reached")
            async with self._slots:
                result = await binding.execute(args)
        except ToolError as error:
            self._counts[f"{binding.source}.{error.code}"] += 1
            raise
        else:
            self._counts[f"{binding.source}.success"] += 1
            return result
        finally:
            self._milliseconds[binding.source] += round(1000 * (time.monotonic() - start))


async def build_registry(
    config: Mapping,
    *,
    environ: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ToolRegistry:
    """Build the call's tool catalog from static configuration and discovery."""
    environ = os.environ if environ is None else environ
    bindings: list[_Binding] = []
    servers: list[McpServer] = []
    if (action_config := section(config, "data_actions")) is not None:
        actions = DataActions(action_config, environ, transport)
        bindings.extend(
            _Binding("data_actions", action.policy, partial(actions.execute, action))
            for action in actions.actions
        )
    if (mcp_config := section(config, "mcp")) is not None:
        if mcp_config.keys() - {"enabled", "servers"}:
            raise ToolError("invalid_tool_config")
        entries = list_value(mcp_config.get("servers"), 4, "invalid_tool_config")
        if not entries:
            raise ToolError("invalid_tool_config")
        for entry in entries:
            server = McpServer(object_value(entry, "invalid_tool_config"), environ, transport)
            servers.append(server)
            bindings.extend(
                _Binding("mcp", tool.policy, partial(server.execute, tool)) for tool in server.tools
            )
    registry = ToolRegistry(bindings)
    for server in servers:
        await server.discover()
    return registry
