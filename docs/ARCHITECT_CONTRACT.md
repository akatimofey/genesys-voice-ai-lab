# Architect integration contract

For deployment and per-call selection in the unified candidate, use the [current Architect handoff](ARCHITECT_QUICKSTART.md). The design below records the original first-call proposal and its routing contract.

Status **Proposed for review** · 2026-12-09 · DEV Sandbox, EU Ireland (`mypurecloud.ie`, `eu-west-1`). The middleware team owns the endpoint, configuration and security evidence. The Architect engineer owns the flow, prompts used after the action, queue and test-number routing. The owner approves activation, publishing and the test window. [Genesys region reference](https://help.genesys.cloud/articles/aws-regions-for-genesys-cloud-deployment/)

## Audio Connector integration

| Setting | Proposal and verification |
| --- | --- |
| Integration | A dedicated DEV Audio Connector instance, example label `DEV Voice AI Lab`. Confirm AppFoundry entitlement and the engineer's integration view access before configuring the inbound flow. |
| Base Connection URI | `wss://<dev-hostname>/audiohook` on standard port 443, with a publicly trusted certificate. Internal VM origin is loopback on port `8080`. |
| Connector ID | Fixed DEV identifier such as `lab-openai`. Genesys appends the ID. Target call path is `/audiohook/lab-openai`, subject to verifying exact slash joining and the activation probe URI. Configure only exact paths that the verified behavior requires, preserve the signed target and authority, and keep the base health check private. |
| API Key | Placeholder `<DEV_AUDIO_CONNECTOR_API_KEY>`. Genesys sends `X-API-KEY`. Use a unique value for this integration and bind it to the approved organization. |
| Client Secret | Placeholder `<DEV_AUDIO_CONNECTOR_SIGNING_SECRET_BASE64>`. Both parties configure the same nonempty base64-encoded key material via approved storage. Middleware checks the Genesys HMAC-SHA256 HTTP message signature, freshness, nonce/replay and signed tenant/session context before admitting a call. |
| Activation | The owner and integration operator authorize activation after the security and tunnel gates. The authenticated connection probe must negotiate configured media and report supported languages when requested. It must handle synthetic audio, protocol ping and close without contacting the provider. Confirm the effective request paths and new socket identifiers using controlled evidence. [Genesys connection probe](https://developer.genesys.cloud/devapps/audiohook/patterns-and-practices#connection-probe) |
| Media | Offer/answer selects the offered external-channel mono `PCMU`, 8000 Hz, and echoes the selected descriptor. Test the actual DEV offer and reject unsupported selections with a protocol error. [Genesys media format](https://developer.genesys.cloud/devapps/audiohook/protocol-reference#media-format) |

Credential values belong in the integration credential settings and approved middleware secret storage. Audio Connector signing credentials are separate from OAuth client credentials for optional Data Actions and from the AI provider key. The server verifies `Signature` and `Signature-Input` per the Genesys profile. See [integration configuration](https://help.genesys.cloud/articles/configure-and-activate-audio-connector-in-genesys-cloud/), [Call Audio Connector action](https://help.genesys.cloud/articles/call-audio-connector-action/), [Genesys security specification](https://yeticms-api.genesys.cloud/assets/gc-dev-center/devapps/audiohook/security.md), and [Security audit](SECURITY_AUDIT.md).

## Proposed first-call variables

Use Architect `String` variables for both directions. The middleware fixture contract uses the case-sensitive keys shown below. The lab selects the provider configuration from a server-side allowlist tied to the connector. Protocol metadata such as organization, session, conversation, ANI and DNIS is separate from custom input variables. The first call uses synthetic content and does not forward phone numbers or any customer metadata to the provider. [Audio Connector overview](https://help.genesys.cloud/articles/about-audio-connector/)

| Input key | Type | First-call requirement | Example or behavior |
| --- | --- | --- | --- |
| `AI_VENDOR` | String | Required for a call | `openai`. Must match the server's allowed connector configuration. |
| `LANGUAGE` | String | Optional | `en-US`. Default to `en-US` when absent. First qualification fixes one language. |
| `AI_MODEL`, `AI_VOICE` | String each | Optional fixed echoes | Example `gpt-realtime-2.1`, `marin`. Omit to use approved server values. If supplied, require an exact match to the selected profile. |
| `AI_MAX_OUTPUT_TOKENS` | String | Optional fixed echo | Example `128`, subject to the selected model's supported settings. Server owns the limit and rejects an unapproved override. |

Use the listed keys for the first flow. The runtime uses the configured default even if `AI_VENDOR` is omitted. For a profile that explicitly configures corresponding values, the resolver also accepts String echoes of `AI_SYSTEM_PROMPT` / `OPENAI_SYSTEM_PROMPT`, `AGENT_NAME`, `COMPANY_NAME`, `SUCCESS_PROMPT`, `ESCALATION_PROMPT`, `AI_TEMPERATURE` / `OPENAI_TEMPERATURE`, `OPENAI_MAX_OUTPUT_TOKENS`, the active vendor's `<VENDOR>_MODEL` and `<VENDOR>_VOICE`, `GROK_REASONING_EFFORT` and `GROK_KEYTERMS`. Echoes cannot change server policy. Unset or unmatched options are rejected.

`CUSTOMER_DATA`, `DATA_ACTION_IDS`, `DATA_ACTION_DESCRIPTIONS` and `MCP_TOOLS_JSON` are rejected in Architect input. The lab exposes optional reviewed Data Actions and MCP through an operator-managed tool registry, with both disabled for the first call. Model and vendor controls never select a URL or credentials. [Tool integrations](TOOL_INTEGRATIONS.md) · [Pinned upstream inputs](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/blob/87f3a3f64d4b7dc8b4572796afab275c4cb8550d/audio_hook_server.py#L427-L555)

| Output key | Type | First-call requirement | Example or behavior |
| --- | --- | --- | --- |
| `ESCALATION_REQUIRED` | String | Required on completed `disconnect` | Exactly `"true"` for handoff or `"false"` for resolved. |
| `ESCALATION_REASON` | String | Required when escalation is true | Fixed lab code `caller_requested_agent`. Normal completion supplies an empty string. The flow does not use this value as a queue name. |
| `CONVERSATION_DURATION` | String | Optional diagnostics | Decimal seconds, e.g. `"24.3"`. Architect may leave it unmapped. |
| `errorType`, `errorMessage` | String each | Genesys action failure outputs | Map separately under Failure Outputs. `errorType` identifies the platform failure category. `errorMessage` can be empty or `NOT_SET`. Handle it as diagnostic data and avoid copying it to participant data or playing it. |

The upstream bridge also returns `CONVERSATION_SUMMARY`, `COMPLETION_SUMMARY`, `TOTAL_INPUT_TEXT_TOKENS`, `TOTAL_INPUT_CACHED_TEXT_TOKENS`, `TOTAL_INPUT_AUDIO_TOKENS`, `TOTAL_INPUT_CACHED_AUDIO_TOKENS`, `TOTAL_OUTPUT_TEXT_TOKENS`, `TOTAL_OUTPUT_AUDIO_TOKENS` and provider-dependent `TOTAL_VOICE_SECONDS` as strings. First-call routing does not rely on any of these fields. The lab records coarse usage through middleware observability subject to data approval. Genesys populates mapped session outputs on the Success path after successful bot session completion. [Genesys output mapping FAQ](https://help.genesys.cloud/faqs/how-can-i-pass-output-data-from-the-third-party-bot-to-the-architect-flow-when-using-the-call-audio-connector-action/) · [Pinned upstream outputs](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/blob/87f3a3f64d4b7dc8b4572796afab275c4cb8550d/audio_hook_server.py#L713-L739)

## Example inbound flow for DEV review

1. Use a dedicated test number and synthetic greeting. Add one **Bot → Call Audio Connector** action named `DEV OpenAI Realtime`. Select `DEV Voice AI Lab` and set Connector ID to `lab-openai`.
2. Set `AI_VENDOR` to `openai` and optionally `LANGUAGE` to `en-US`. Map the outputs `ESCALATION_REQUIRED` and `ESCALATION_REASON` to `Flow.LabEscalationRequired` and `Flow.LabEscalationReason`. Map action failure outputs to `Task.LabConnectorErrorType` and `Task.LabConnectorErrorMessage`.
3. On Success, require `Flow.LabEscalationRequired` to be set. For `"false"`, proceed to the flow's normal closing step and disconnect. For `"true"`, use the handoff branch and transfer to `<DEV_TEST_QUEUE>`. Missing or unexpected flags take the safe fallback path. The flow owner handles the Transfer to ACD failure path with a short fallback announcement and clean exit.
4. On connector Failure, use a short neutral prompt and route via the same approved queue or an approved test disconnect path. A caller hang-up ends the interaction and triggers cleanup. Avoid automatically repeating the action in this first flow.

For the first authorized call, the test caller says a synthetic query such as “What is this lab for?” and asks the assistant to finish. Pass means the call reaches the selected `openai` profile, plays intelligible response audio in both directions, takes Success with `"false"` and cleans up the provider and connector sessions. Follow with one escalation case and one induced controlled provider-unavailable case as specified in the [test strategy](TEST_STRATEGY.md). Any dial, integration activation, queue change or flow publication requires the Stage 02 approval and owner-supplied DEV identifiers.
