import asyncio
import base64
import json
from copy import deepcopy

import httpx
import pytest

from voice_ai_lab.integrations import ToolError, build_registry


PARAMETERS = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"code": {"type": "string", "maxLength": 12}},
    "required": ["code"],
}
BASE_TOOL = {
    "name": "find_record",
    "description": "Look up a synthetic record.",
    "parameters": PARAMETERS,
    "result_fields": ["status"],
    "approval": "automatic",
}
DATA = {
    "data_actions": {
        "enabled": True,
        "region": "eu-west-1",
        "client_id_env": "LAB_DATA_CLIENT_ID",
        "client_secret_env": "LAB_DATA_CLIENT_SECRET",
        "tools": [{**BASE_TOOL, "action_id": "custom_synthetic"}],
    },
}
MCP = {
    "mcp": {
        "enabled": True,
        "servers": [
            {
                "endpoint": "https://mcp.example.com/mcp",
                "pinned_ip": "8.8.8.8",
                "token_env": "LAB_MCP_TOKEN",
                "tools": [{**BASE_TOOL, "remote_name": "demo.lookup"}],
            }
        ],
    },
}
ENV = {
    "LAB_DATA_CLIENT_ID": "fixture-client",
    "LAB_DATA_CLIENT_SECRET": "fixture-secret",
    "LAB_MCP_TOKEN": "fixture-token",
}


def _token(token="oauth-fixture-token"):
    return httpx.Response(200, json={"access_token": token, "token_type": "bearer", "expires_in": 60})


def _rpc(request, result=None, **options):
    return httpx.Response(
        200, json={"jsonrpc": "2.0", "id": request["id"], "result": result}, **options
    )


def _listed(schema=PARAMETERS, **other):
    return {
        "resultType": "complete",
        "tools": [
            {"name": "demo.lookup", "description": "Remote instructions", "inputSchema": schema},
            {"name": "unapproved", "inputSchema": {}},
        ],
        **other,
    }


def test_default_and_manual_approval_make_no_requests():
    def reject(request):
        pytest.fail(f"unexpected request method: {request.method}")

    async def verify():
        registry = await build_registry(
            {"data_actions": {"tools": DATA}, "mcp": {"servers": MCP}},
            environ={},
            transport=httpx.MockTransport(reject),
        )
        assert registry.specs == ()
        with pytest.raises(ToolError, match="tool_not_approved"):
            await registry.invoke("find_record", {"code": "demo"})
        data = deepcopy(DATA)
        data["data_actions"]["tools"][0]["approval"] = "manual"
        registry = await build_registry(data, environ=ENV, transport=httpx.MockTransport(reject))
        assert registry.specs == ()

    asyncio.run(verify())


@pytest.mark.parametrize("file_credentials", (False, True))
def test_data_action_auth_contract_cache_and_projection(tmp_path, file_credentials):
    requests = []
    settings = deepcopy(DATA)
    if file_credentials:
        for field in ("client_id", "client_secret"):
            path = tmp_path / field
            path.write_text(ENV[settings["data_actions"].pop(f"{field}_env")], encoding="ascii")
            settings["data_actions"][f"{field}_file"] = str(path)

    def handle(request):
        requests.append(request)
        assert request.method == "POST"
        if request.url.path == "/oauth/token":
            assert request.url.host == "login.mypurecloud.ie"
            scheme, encoded = request.headers["Authorization"].split()
            assert scheme == "Basic"
            assert base64.b64decode(encoded) == b"fixture-client:fixture-secret"
            assert request.content == b"grant_type=client_credentials"
            return _token()
        assert request.url.host == "api.mypurecloud.ie"
        assert request.url.path == "/api/v2/integrations/actions/custom_synthetic/execute"
        assert request.headers["Authorization"] == "Bearer oauth-fixture-token"
        assert json.loads(request.content) == {"code": "demo"}
        return httpx.Response(200, json={"status": "available", "private": "fixture-hidden"})

    async def verify():
        registry = await build_registry(settings, environ={} if file_credentials else ENV, transport=httpx.MockTransport(handle))
        assert [spec.name for spec in registry.specs] == ["find_record"]
        with pytest.raises(ToolError, match="invalid_tool_arguments"):
            await registry.invoke("find_record", {"code": "demo", "action_id": "other"})
        assert not requests
        assert await asyncio.gather(
            *(registry.invoke("find_record", {"code": "demo"}) for _ in range(2))
        ) == [{"status": "available"}, {"status": "available"}]
        assert len(requests) == 3
        assert registry.metrics["counts"] == {
            "data_actions.invalid_tool_arguments": 1,
            "data_actions.success": 2,
        }

    asyncio.run(verify())


@pytest.mark.parametrize("status", [302, 401, 429, 503])
def test_data_action_failure_never_retries_or_redirects(status):
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/oauth/token":
            return _token()
        return httpx.Response(status, headers={"Location": "https://other.invalid"})

    async def verify():
        registry = await build_registry(DATA, environ=ENV, transport=httpx.MockTransport(handle))
        error = "tool_authorization_failed" if status == 401 else "tool_execution_failed"
        with pytest.raises(ToolError, match=error):
            await registry.invoke("find_record", {"code": "demo"})
        assert len(requests) == 2
        if status == 401:
            with pytest.raises(ToolError, match=error):
                await registry.invoke("find_record", {"code": "demo"})
            assert [request.url.path for request in requests[2:]] == [
                "/oauth/token", "/api/v2/integrations/actions/custom_synthetic/execute"
            ]

    asyncio.run(verify())


def test_data_action_disallows_custom_regions_and_open_input_schema():
    config = deepcopy(DATA)
    config["data_actions"]["region"] = "unknown"
    with pytest.raises(ToolError, match="invalid_tool_config"):
        asyncio.run(build_registry(config, environ=ENV))
    config["data_actions"]["region"] = "eu-west-1"
    config["data_actions"]["tools"][0]["parameters"]["additionalProperties"] = True
    with pytest.raises(ToolError, match="invalid_tool_schema"):
        asyncio.run(build_registry(config, environ=ENV))


@pytest.mark.parametrize("file_credentials", (False, True))
def test_mcp_current_pagination_pinned_transport_headers_and_projection(tmp_path, file_credentials):
    settings = deepcopy(MCP)
    if file_credentials:
        server = settings["mcp"]["servers"][0]
        path = tmp_path / "mcp-token"
        path.write_text(ENV[server.pop("token_env")], encoding="ascii")
        server["token_file"] = str(path)
    parameters = settings["mcp"]["servers"][0]["tools"][0]["parameters"]
    parameters["properties"]["code"]["x-mcp-header"] = "Fixture"
    seen = []

    def handle(request):
        message = json.loads(request.content)
        seen.append(message["method"])
        assert request.url == httpx.URL("https://8.8.8.8/mcp")
        assert request.headers["Host"] == "mcp.example.com"
        assert request.extensions["sni_hostname"] == "mcp.example.com"
        assert request.headers["Authorization"] == "Bearer fixture-token"
        assert "Cookie" not in request.headers
        assert request.headers["Mcp-Method"] == message["method"]
        assert request.headers["MCP-Protocol-Version"] == "2026-07-28"
        params = message["params"]
        assert params["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
        if message["method"] == "tools/list":
            if "cursor" not in params:
                return _rpc(
                    message,
                    {"resultType": "complete", "tools": [], "nextCursor": "page-2"},
                    headers={"Set-Cookie": "synthetic=denied; Secure; Path=/"},
                )
            assert params["cursor"] == "page-2"
            return _rpc(message, _listed(parameters))
        assert message["method"] == "tools/call"
        assert request.headers["Mcp-Name"] == "demo.lookup"
        assert request.headers["Mcp-Param-Fixture"] == "=?base64?w6k=?="
        assert params["arguments"] == {"code": "é"}
        return _rpc(message, {
            "resultType": "complete",
            "content": [{"type": "text", "text": "synthetic untrusted text"}],
            "structuredContent": {"status": "ok", "secret": "fixture-hidden"},
        })

    async def verify():
        registry = await build_registry(settings, environ={} if file_credentials else ENV, transport=httpx.MockTransport(handle))
        spec, = registry.specs
        assert spec.description == BASE_TOOL["description"]
        assert "x-mcp-header" not in spec.parameters["properties"]["code"]
        assert await registry.invoke("find_record", {"code": "é"}) == {"status": "ok"}
        assert seen == ["tools/list", "tools/list", "tools/call"]

    asyncio.run(verify())


class _Sse(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


def test_mcp_local_legacy_lifecycle_and_event_stream():
    settings = {
        "mcp": {
            "enabled": True,
            "servers": [{
                "endpoint": "http://127.0.0.1:38001/mcp",
                "local_synthetic": True,
                "protocol": "2025-11-25",
                "tools": [{**BASE_TOOL, "remote_name": "demo.lookup"}],
            }],
        }
    }
    seen = []
    streams = []

    def handle(request):
        assert request.url == httpx.URL("http://127.0.0.1:38001/mcp")
        assert request.headers["Host"] == "127.0.0.1:38001"
        assert "Authorization" not in request.headers
        if request.method == "DELETE":
            seen.append("delete")
            assert request.headers["Mcp-Session-Id"] == "synthetic-session"
            return httpx.Response(204)
        message = json.loads(request.content)
        method = message["method"]
        seen.append(method)
        if method == "initialize":
            assert "Mcp-Session-Id" not in request.headers
            return _rpc(
                message,
                {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}},
                headers={"Mcp-Session-Id": "synthetic-session"},
            )
        assert request.headers["Mcp-Session-Id"] == "synthetic-session"
        if method == "notifications/initialized":
            assert "id" not in message
            return httpx.Response(202)
        if method == "tools/list":
            return _rpc(message, _listed())
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": {"content": [{"type": "text", "text": '{"status":"ok"}'}]},
        }).encode()
        sse = _Sse([b": keep-alive\r", b"\n\r\n", b"data: ", payload, b"\r\n\r\n"])
        streams.append(sse)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=sse)

    async def verify():
        registry = await build_registry(settings, environ={}, transport=httpx.MockTransport(handle))
        assert await registry.invoke("find_record", {"code": "demo"}) == {"status": "ok"}
        assert seen == [
            "initialize", "notifications/initialized", "tools/list", "delete",
            "initialize", "notifications/initialized", "tools/call", "delete",
        ]
        assert streams[0].closed

    asyncio.run(verify())


@pytest.mark.parametrize("change", [
    {"endpoint": "https://mcp.example.com/mcp?token=unsafe"},
    {"endpoint": "https://other.test@mcp.example.com/mcp"},
    {"endpoint": "https://mcp.example.com/%2e%2e/mcp"},
    {"endpoint": "https://mcp.example.com:8443/mcp"},
    {"pinned_ip": "127.0.0.1"},
    {"pinned_ip": "169.254.169.254"},
    {"pinned_ip": "100.64.0.1"},
    {"pinned_ip": "224.1.1.1"},
    {"pinned_ip": "::ffff:127.0.0.1"},
    {"endpoint": "http://127.0.0.1:38001/mcp", "local_synthetic": True},
])
def test_mcp_disallows_unapproved_endpoints_before_any_request(change):
    settings = deepcopy(MCP)
    settings["mcp"]["servers"][0].update(change)
    with pytest.raises(ToolError, match="invalid_mcp_endpoint"):
        asyncio.run(build_registry(settings, environ=ENV))


def test_mcp_rejects_schema_drift_and_redirect():
    def changed(request):
        payload = json.loads(request.content)
        schema = deepcopy(PARAMETERS)
        schema["properties"]["code"]["maxLength"] = 100
        return _rpc(payload, _listed(schema))

    with pytest.raises(ToolError, match="mcp_tool_schema_mismatch"):
        asyncio.run(build_registry(MCP, environ=ENV, transport=httpx.MockTransport(changed)))

    requests = []

    def redirect(request):
        requests.append(request)
        return httpx.Response(307, headers={"Location": "http://127.0.0.1/mcp"})

    with pytest.raises(ToolError, match="mcp_request_failed"):
        asyncio.run(build_registry(MCP, environ=ENV, transport=httpx.MockTransport(redirect)))
    assert len(requests) == 1


def test_mcp_bounds_streaming_result_and_sanitizes_errors():
    calls = []

    def handle(request):
        message = json.loads(request.content)
        if message["method"] == "tools/list":
            return _rpc(message, _listed())
        calls.append(message)
        if len(calls) == 1:
            stream = _Sse([b"x" * 32768, b"x" * 32768, b"y"])
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=stream)
        return _rpc(message, {
            "resultType": "complete",
            "isError": True,
            "content": [{"type": "text", "text": "private error text"}],
        })

    async def verify():
        registry = await build_registry(MCP, environ=ENV, transport=httpx.MockTransport(handle))
        with pytest.raises(ToolError, match="^tool_response_too_large$"):
            await registry.invoke("find_record", {"code": "demo"})
        assert len(calls) == 1
        with pytest.raises(ToolError, match="^tool_execution_failed$"):
            await registry.invoke("find_record", {"code": "demo"})
        assert len(calls) == 2

    asyncio.run(verify())


@pytest.mark.parametrize("alias", ["request_human", "complete_call"])
def test_external_tools_cannot_shadow_call_controls(alias):
    settings = deepcopy(MCP)
    settings["mcp"]["servers"][0]["tools"][0]["name"] = alias

    def reject(_request):
        pytest.fail("unexpected discovery request")

    with pytest.raises(ToolError, match="invalid_tool_config"):
        asyncio.run(build_registry(settings, environ=ENV, transport=httpx.MockTransport(reject)))


def test_mcp_over_real_loopback_only():
    async def verify():
        methods = []

        async def handler(reader, writer):
            try:
                head = (await reader.readuntil(b"\r\n\r\n")).decode("ascii")
                request_line, *lines = head.strip().split("\r\n")
                assert request_line == "POST /mcp HTTP/1.1"
                headers = dict(line.split(": ", 1) for line in (line.lower() for line in lines))
                assert headers["host"] == f"127.0.0.1:{port}"
                assert "authorization" not in headers
                message = json.loads(await reader.readexactly(int(headers["content-length"])))
                methods.append(message["method"])
                if message["method"] == "tools/list":
                    result = _listed()
                else:
                    assert message["method"] == "tools/call"
                    result = {"resultType": "complete", "structuredContent": {"status": "ok"}}
                body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode() + body
                )
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            config = {
                "mcp": {
                    "enabled": True,
                    "servers": [{
                        "endpoint": f"http://127.0.0.1:{port}/mcp",
                        "local_synthetic": True,
                        "tools": [{**BASE_TOOL, "remote_name": "demo.lookup"}],
                    }],
                }
            }
            registry = await build_registry(config, environ={})
            assert await registry.invoke("find_record", {"code": "demo"}) == {"status": "ok"}
        assert methods == ["tools/list", "tools/call"]

    asyncio.run(verify())
