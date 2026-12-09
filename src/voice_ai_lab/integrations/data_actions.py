"""Genesys Cloud Data Actions for explicitly approved server-side tool aliases."""

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Mapping

import httpx

from .http import BorrowedTransport, client, json_bytes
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

_REGION_DOMAINS = {
    "eu-west-1": "mypurecloud.ie",
    "eu-west-2": "euw2.pure.cloud",
    "eu-central-1": "mypurecloud.de",
    "us-east-1": "mypurecloud.com",
}
_ACTION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


@dataclass(frozen=True)
class DataAction:
    action_id: str
    policy: ToolPolicy


class DataActions:
    def __init__(
        self,
        config: dict,
        environ: Mapping[str, str],
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        reason = "invalid_tool_config"
        if config.keys() - {"enabled", "region", "client_id_env", "client_secret_env", "client_id_file", "client_secret_file", "tools"}:
            raise ToolError(reason)
        region = config.get("region")
        if not isinstance(region, str) or region not in _REGION_DOMAINS:
            raise ToolError(reason)
        domain = _REGION_DOMAINS[region]
        self._token_url = f"https://login.{domain}/oauth/token"
        self._api_origin = f"https://api.{domain}"
        client_id = load_secret(config, "client_id", environ)
        if ":" in client_id:
            raise ToolError("tool_credential_unavailable")
        self._auth = httpx.BasicAuth(client_id, load_secret(config, "client_secret", environ))
        self._transport = BorrowedTransport(transport) if transport is not None else None
        self._token: tuple[str, float] | None = None
        self._token_lock = asyncio.Lock()
        self.actions = tuple(self._parse_actions(config))

    @staticmethod
    def _parse_actions(config: dict):
        reason = "invalid_tool_config"
        entries = list_value(config.get("tools"), 16, reason)
        if not entries:
            raise ToolError(reason)
        for entry in entries:
            entry = object_value(entry, reason)
            if entry.keys() - {
                "name", "description", "action_id", "parameters", "result_fields", "approval"
            }:
                raise ToolError(reason)
            approval = entry.get("approval")
            if approval == "manual":
                continue
            if approval != "automatic":
                raise ToolError(reason)
            action_id = match_string(entry.get("action_id"), _ACTION_ID, reason)
            yield DataAction(action_id, ToolPolicy.from_config(entry))

    async def execute(self, action: DataAction, arguments: dict) -> dict:
        try:
            async with asyncio.timeout(OPERATION_SECONDS), client(self._transport) as http:
                token = await self._access_token(http)
                url = f"{self._api_origin}/api/v2/integrations/actions/{action.action_id}/execute"
                async with http.stream(
                    "POST", url, headers={"Authorization": f"Bearer {token}"}, json=arguments
                ) as response:
                    if response.status_code == 401:
                        if self._token is not None and self._token[0] == token:
                            self._token = None
                        raise ToolError("tool_authorization_failed")
                    if not response.is_success:
                        raise ToolError("tool_execution_failed")
                    return action.policy.project(parse_object(await json_bytes(response)))
        except (TimeoutError, httpx.TimeoutException):
            raise ToolError("tool_timeout") from None
        except httpx.HTTPError:
            raise ToolError("tool_transport_failed") from None

    async def _access_token(self, http: httpx.AsyncClient) -> str:
        async with self._token_lock:
            if self._token is not None and time.monotonic() < self._token[1]:
                return self._token[0]
            started = time.monotonic()
            async with http.stream(
                "POST",
                self._token_url,
                auth=self._auth,
                data={"grant_type": "client_credentials"},
            ) as response:
                if not response.is_success:
                    raise ToolError("tool_authorization_failed")
                payload = parse_object(await json_bytes(response, maximum=8192))
            token = match_string(payload.get("access_token"), BEARER, "tool_authorization_failed")
            kind = payload.get("token_type")
            expires = payload.get("expires_in")
            if (
                not isinstance(kind, str)
                or kind.lower() != "bearer"
                or type(expires) is not int
                or not 1 <= expires <= 86_400
            ):
                raise ToolError("tool_authorization_failed")
            deadline = started + expires - min(30, expires / 10)
            if time.monotonic() >= deadline:
                raise ToolError("tool_authorization_failed")
            self._token = (token, deadline)
            return token
