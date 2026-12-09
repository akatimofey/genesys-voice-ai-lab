# Architect handoff · unified voice lab

Use one inbound **Bot → Call Audio Connector** action in the approved Genesys Cloud CX Sandbox. Share the expected exact hostname and path with the middleware operator. Use a dedicated test number and queue. [Configure Audio Connector](https://help.genesys.cloud/articles/configure-and-activate-audio-connector-in-genesys-cloud/) · [Call Audio Connector action](https://help.genesys.cloud/articles/call-audio-connector-action/)

| Integration field | Value |
| --- | --- |
| Base Connection URI | `wss://<approved-dev-host>/audiohook` with a trusted certificate on port 443 |
| Connector ID | `lab-voice` in the packaged example. The middleware route is `/audiohook/lab-voice`. Confirm the exact paths used for activation and for calls. |
| API Key and Client Secret | Enter the approved DEV Audio Connector API key and matching Base64 signing secret in the integration credential settings. The middleware operator installs the matching files. The app verifies the original Host, request target, signed identity and freshness. |
| Activation and media | Keep the call path closed during the signed probe. The base path negotiates 8 kHz external mono PCMU and completes without a provider session. |

## Select a profile per call

Set the following literal **String** values in Architect. The middleware operator installs the matching entries from the [six-profile TOML](../config/multi-provider.example.toml). The first two live test priorities are OpenAI Realtime and ElevenLabs Realtime.

| Adapter | `AI_PROFILE` | `AI_VENDOR` | `AI_MODEL` | `AI_VOICE` | `LANGUAGE` |
| --- | --- | --- | --- | --- | --- |
| OpenAI Realtime | `openai` | `openai` | `gpt-realtime-2.1` | `marin` | `en-US`, `uk-UA`, `ru-RU` in the example |
| ElevenLabs Realtime | `elevenlabs` | `elevenlabs` | `eleven_realtime_v1_mini` | `brian` | `en-US` |
| OpenAI GPT-Live | `gpt-live` | `openai` | `gpt-live-1.1` | `marin` | `en-US` |
| Google Gemini Live | `gemini` | `gemini` | `gemini-4-live` | `Kore` | `en-US` |
| xAI Grok Voice | `grok` | `grok` | `grok-voice-3.0` | `eve` | `en-US` |
| Phonic AI | `phonic` | `phonic` | `phonic-1.1` | `grant` | `en-US` |

For a switch, set `AI_PROFILE` alone to the named profile. Alternatively, set `AI_VENDOR` and `AI_MODEL` to select an exact configured profile. `AI_VOICE` can narrow the selection. With several matches including the configured default, the default wins. Other ambiguous selections take Failure. With the selectors omitted, the call uses the configured default. When both forms are supplied, every value must agree with the named profile. A missing key returns the connector Failure path for that profile. Use the existing vendor-specific `<VENDOR>_MODEL` and `<VENDOR>_VOICE` aliases only when they correspond to the same selection.

The operator can add a named profile for a new approved model or voice in the same API family, language set, prompt, persona, farewell, VAD or tool configuration. Reload the server configuration before choosing it in a call. Pass optional echoes only if they match that profile exactly:

- `AI_SYSTEM_PROMPT` / `OPENAI_SYSTEM_PROMPT`, `AGENT_NAME`, `COMPANY_NAME`, `SUCCESS_PROMPT`, `ESCALATION_PROMPT`.
- `AI_TEMPERATURE` / `OPENAI_TEMPERATURE`, `AI_MAX_OUTPUT_TOKENS` / `OPENAI_MAX_OUTPUT_TOKENS`, `AI_TURN_DETECTION`, and the configured `AI_VAD_*` entries such as `AI_VAD_THRESHOLD`.
- `GROK_REASONING_EFFORT` and `GROK_KEYTERMS` where configured. Use the [provider matrix](PROVIDER_CAPABILITIES.md) for mode-specific options.

Enter API keys, endpoints, Data Action IDs, MCP server URLs and tool schemas in the operator-managed configuration. To test tools, enable the approved integration catalog and list the approved function aliases in `profiles.<name>.tools`. Leave `tools` empty on other profiles. Use a synthetic read-only Data Action and an MCP tool first. [Tool setup and examples](TOOL_INTEGRATIONS.md)

## Map outcomes and route

Map these connector output variables to Architect Strings:

| Key | Handling |
| --- | --- |
| `ESCALATION_REQUIRED`, `ESCALATION_REASON` | On Success, `"true"` goes to **Transfer to ACD** for the approved test queue. `"false"` follows the normal closing branch. Unset or unexpected values use the fallback. |
| `CONVERSATION_DURATION` | Diagnostic seconds. |
| `CONVERSATION_SUMMARY`, `COMPLETION_SUMMARY` | Optional, synthetic summaries when enabled. Keep out of routing and participant data. |
| `TOTAL_INPUT_TEXT_TOKENS`, `TOTAL_INPUT_CACHED_TEXT_TOKENS`, `TOTAL_INPUT_AUDIO_TOKENS`, `TOTAL_INPUT_CACHED_AUDIO_TOKENS`, `TOTAL_OUTPUT_TEXT_TOKENS`, `TOTAL_OUTPUT_AUDIO_TOKENS`, `TOTAL_VOICE_SECONDS` | Map only needed counters. Unavailable provider measurements are omitted. |

Under Failure Outputs, map `errorType` and `errorMessage` to task diagnostic variables. Use a short fallback announcement and the approved test queue or disconnect. Keep a distinct Transfer to ACD failure branch. Once the signed activation probe passes, verify one completion, one request for a human and one unavailable-provider call. Architect performs the transfer. [Output variable mapping](https://help.genesys.cloud/faqs/how-can-i-pass-output-data-from-the-third-party-bot-to-the-architect-flow-when-using-the-call-audio-connector-action/)
