# Data Actions and MCP

The LOCAL and first DEV comparison profiles keep both integrations disabled. In DEV, enable the reviewed catalog and name the approved aliases in a named profile's `tools` array. The AI provider receives the function alias, description and approved input schema. The operator owns the tool IDs, servers, credentials and permissions.

## Genesys Data Actions

Enable `[data_actions]` and select a supported Genesys AWS region. The fixed mappings are `eu-west-1` to `mypurecloud.ie`, `eu-west-2` to `euw2.pure.cloud`, `eu-central-1` to `mypurecloud.de`, and `us-east-1` to `mypurecloud.com`. Confirm the owner-authorized organization's region before selecting a setting. [Genesys regions](https://help.genesys.cloud/articles/aws-regions-for-genesys-cloud-deployment/) · [Required Genesys domains](https://help.genesys.cloud/articles/required-genesys-cloud-domains/)

Set `client_id_env` and `client_secret_env` to the names of variables injected by the operator's approved secret store. Use a dedicated least-privilege client. Keep these credentials separate from Audio Connector signing and provider credentials. The middleware requests a bearer token from the regional login host using OAuth client credentials, caches it ahead of expiry, and executes the configured action once using `POST /api/v2/integrations/actions/{actionId}/execute` on the regional API host. An API 401 invalidates the cached token for a later invocation. Timeouts, 401s, redirects, rate limits, and other failures never replay the action. The vendor SDK identifies `integrations:action:execute` as one supported permission. [Genesys OAuth client](https://help.genesys.cloud/articles/create-an-oauth-client/) · [Client credentials reference](https://github.com/MyPureCloud/platform-client-sdk-python/blob/master/README.md#client-credentials-grant) · [Execute action contract](https://github.com/MyPureCloud/platform-client-sdk-python/blob/master/build/docs/IntegrationsApi.md#post_integrations_action_execute)

For Compose, use `client_id_file` and `client_secret_file` pointing to absolute paths under `/run/secrets/`. For each credential choose the file option or its corresponding `_env` option. Each `[[data_actions.tools]]` entry supplies `action_id`, `name`, `description`, `parameters`, `result_fields`, and `approval`. Approve the exact published action and its downstream behavior before enabling it. Supply the published input contract as a closed schema and include only fields safe to send to the provider.

## Model Context Protocol

Enable `[mcp]` and configure each `[[mcp.servers]]` with an exact `endpoint`, an operator-verified public IPv4 `pinned_ip`, and optionally a `token_env` for a narrowly scoped, server-issued bearer token. Public endpoints use HTTPS port 443, with a hostname and a fixed path made from letters, numbers, underscores, hyphens, and path separators. The app dials the pinned address and verifies the endpoint's hostname in TLS. It disables redirects, alternate paths, proxy environment settings, and cookie reuse. Configure deployment egress to match the approved pins and review any address change before applying it. The explicit local synthetic exception takes `local_synthetic = true` and a credential-free `http://127.0.0.1:<port>/<path>` endpoint on port 1024 or higher without `pinned_ip` or `token_env`.

The default revision is `2026-07-28`. Set `protocol = "2025-11-25"` for a reviewed server that needs the older initialization handshake. The client handles JSON and request-scoped SSE results, discovers up to four pages, and compares each approved remote input schema against the local policy. Client metadata and routing headers follow the selected protocol. Current-version `x-mcp-header` fields must appear in both schemas, and any mirrored values should be safe for infrastructure intermediaries to see. Scope covers function discovery and calls with complete results. Subscription streams, extensions, elicitation, interactive approval, and dynamically discovered OAuth clients are outside the lab scope. [Current Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) · [Current tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) · [Legacy lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)

For Compose, use absolute `token_file` under `/run/secrets/` when the endpoint requires a token, or use `token_env` in a host launch. Each `[[mcp.servers.tools]]` entry supplies `remote_name` in place of the Data Action ID and uses the same approval, schema, and projection fields. Function names must be distinct across integrations. Use approved remote tools that return structured JSON objects or one text block containing such an object. The middleware runs these calls through the app's registry.

## Scoped tool example

Add the aliases to the chosen profile's existing section using `tools = ["fixture_data_lookup", "fixture_mcp_lookup"]`. Replace the placeholder IDs, endpoint and verified pin before enabling this configuration. Match the schema to each published tool.

```toml
[data_actions]
enabled = true
region = "eu-west-1"
client_id_file = "/run/secrets/data-action-client-id"
client_secret_file = "/run/secrets/data-action-client-secret"

[[data_actions.tools]]
action_id = "REPLACE_WITH_APPROVED_ACTION_ID"
name = "fixture_data_lookup"
description = "Read the synthetic Data Action status."
approval = "automatic"
result_fields = ["status"]
parameters = {type = "object", properties = {}, required = [], additionalProperties = false}

[mcp]
enabled = true

[[mcp.servers]]
endpoint = "https://mcp.example.invalid/tools"
pinned_ip = "REPLACE_WITH_VERIFIED_PUBLIC_IPV4"
token_file = "/run/secrets/mcp-token"

[[mcp.servers.tools]]
remote_name = "fixture.lookup"
name = "fixture_mcp_lookup"
description = "Read the synthetic MCP status."
approval = "automatic"
result_fields = ["status"]
parameters = {type = "object", properties = {}, required = [], additionalProperties = false}
```

## Shared policy

Set `approval = "automatic"` only after a human has reviewed a safe tool for automatic execution. A `"manual"` entry stays out of the model's catalog. The current lab has no interactive approval channel. Use closed object schemas with explicit properties. Nested objects, bounded arrays, primitive types, enum and const values, and basic numeric and length constraints are supported. Schema references, composition, and regular expressions are outside the subset. The approved `result_fields` list names up to 12 top-level scalar fields. Use status labels and other approved low-sensitivity values for string fields. The projection omits every unlisted field and bounds the result bytes and printable string length. Treat returned text as untrusted and exclude sensitive values from the approved fields.

Tool requests have a five-second total deadline. Model arguments are limited to 4 KiB and integration response bodies to 64 KiB. Eight operations may run concurrently across the server process. Errors use generic categories, and metrics contain integration, outcome, and cumulative duration. Keep HTTP client tracing suppressed to avoid request metadata in logs. The caller sees the generic tool-unavailable result if the engine catches an integration failure.

## Verification

LOCAL verification covers a mock Genesys API and synthetic MCP peers, including one real IPv4 loopback server without credentials. It checks token acquisition and reuse, no action retry, schema validation and drift, result projection, the current and legacy MCP lifecycle, SSE, routing headers, URL and public-address policy, and bounded results. Public TLS and operator egress rules need DEV validation before external use. No Genesys organization or external MCP service was called. [Offline tests](../tests/test_integrations.py)
