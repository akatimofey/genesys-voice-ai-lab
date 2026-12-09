# Functional parity and verification

Reference behavior was inventoried at upstream `87f3a3f64d4b7dc8b4572796afab275c4cb8550d`. The lab uses the reference capabilities as requirements and official public specifications as implementation contracts. `OFFLINE VERIFIED` includes original fixtures or fake transports. `IMPLEMENTED` means the capability is present with narrower evidence. `BLOCKED`, `NOT IMPLEMENTED`, and `UNSUPPORTED BY PROVIDER` denote identified gaps. No live verification has run for any row. Terms used in the test column refer to files under `tests/`.

| ID | Stage 00 reference behavior | Specification | Lab implementation | Configuration / interface | Evidence | Offline / implementation status | Live verification | Difference |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F01 | WSS upgrade and health | [Genesys security][G] | Exact `Host` and route matching, internal health and readiness | `genesys.authority`, `route` | `test_security`, `test_audiohook` | OFFLINE VERIFIED | NOT RUN | TLS terminates outside container. |
| F02 | Static API key | [Genesys security][G] | HMAC-SHA256 draft-11 verification, key binding | Connector credentials files | `test_security` | OFFLINE VERIFIED | NOT RUN | Secret and signature mandatory for lab. |
| F03 | Presence of org/session IDs | [Genesys security][G] | Signed tenant and session binding, bounded atomic replay and freshness | One allowed organization | `test_security`, `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Single worker; generic denials. |
| F04 | Empty-media activation probe | [Genesys probe][P] | Authenticated probe with offered PCMU, languages, close and no provider | `probe_on_base` | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Effective DEV activation URI still to capture. |
| F05 | Picks 8 kHz PCMU | [AudioHook media][A] | Exact mono external PCMU offer and answer | Fixed media policy | `test_audiohook`, `test_audio` | OFFLINE VERIFIED | NOT RUN | L16 offered by Genesys, outside first profile. |
| F06 | JSON control and sequence reads | [AudioHook][A] | Version, sequence/ack, message/schema and open/close state | AudioHook v2 | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Invalid transactions fail with generic errors. |
| F07 | `ping`/`pong` | [AudioHook][A] | Validated control keepalive | Protocol | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | No AI allocation for probe ping. |
| F08 | Ignores pause/resume/update | [AudioHook][A] | Handles supported notifications and `update` exchange | Protocol | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | No server-initiated negotiation update or session reconnection. |
| F09 | Binary bidirectional PCMU | [AudioHook][A] | Bounds input audio and paces 20 ms frames | Fixed media | `test_audiohook`, `test_audio` | OFFLINE VERIFIED | NOT RUN | Explicit backpressure and early-audio limits. |
| F10 | Playback/interrupt | [AudioHook][A] · [OpenAI Realtime][O] | Clears playback, emits barge-in and reports measured local send position | Provider capability | `test_audiohook`, `test_providers` | OFFLINE VERIFIED | NOT RUN | Actual caller playout with the Cloud endpoint remains unmeasured. |
| F11 | μ-law and PCM conversion | [ITU-T G.711][U] | PCM16 and PCMU codecs, resampler and bounded base64 | Provider transport | `test_audio`, `test_providers_additional` | OFFLINE VERIFIED | NOT RUN | Avoid transcoding for native PCMU. |
| F12 | Per-call task lifecycle | [AudioHook][A] | Timeouts, cancellation, buffer limits and state cleanup | Single worker, `max_session_seconds` | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | No arbitrary retry of a billable socket. |
| F13 | Provider/transport error | [AudioHook][A] | Generic error disconnect, client `close` then server `closed` | Architect Failure | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Error details omitted from wire. |
| F14 | Resolved termination | [AudioHook][A] | Allowlisted `complete_call` and string result | `call_controls` | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | First-call policy controls model tool exposure. |
| F15 | Escalation | [Call Audio Connector][C] | `request_human` returns string escalation flag and policy reason | Architect Success output | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Architect chooses and executes the transfer. |
| F16 | Caller ends call | [AudioHook][A] | Provider release and terminal close handling | Protocol | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | No optional summary on caller hang-up. |
| F17 | Per-call provider, model and voice | [Provider capabilities][V] | Named profiles or exact selectors resolve to a configured combination and isolated credential | AI_PROFILE, AI_VENDOR, AI_MODEL, AI_VOICE, LANGUAGE | test_configuration, test_audiohook, unified container selection | OFFLINE VERIFIED | NOT RUN | Ambiguity and missing credentials use Failure. |
| F18 | Prompt, persona and farewell inputs | [Call Audio Connector][C] | Server profile selects instructions, persona and approved farewell | See [input contract][I] | test_configuration, test_audiohook | OFFLINE VERIFIED | NOT RUN | Standalone farewell varies by adapter. |
| F19 | OpenAI Realtime | [OpenAI Realtime][O] | Native PCMU, VAD, local functions, cancel/truncate and usage | `gpt-realtime-2.1` | `test_providers`, signed `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Account/model entitlement unverified. |
| F20 | OpenAI GPT-Live voice | [GPT-Live][L] | Separate full-duplex documented PCMU transport, cumulative usage/close | `gpt-live-1.1` | `test_providers_additional` | OFFLINE VERIFIED | NOT RUN | Current documented model replaces deprecated default. |
| F21 | GPT-Live reasoning backend | [GPT-Live delegation][GL] | Optional managed GPT-6 Luna with bounded output and correlated usage. Tool mode is configurable. | gpt_live_backend_model, gpt_live_reasoning_effort | test_providers_additional, test_unified_providers | OFFLINE VERIFIED | NOT RUN | Backend budget controls handled requests and cannot guarantee billing. |
| F22 | ElevenLabs speech to speech | [Eleven Realtime][E] | Session secret mint and WebSocket conversation, PCMU/PCM24, tool/VAD events | `eleven_realtime_v1_mini`, `elevenlabs_codec` | `test_providers_additional` | OFFLINE VERIFIED | NOT RUN | Account rollout and scoped transport acceptance are unverified. |
| F23 | Gemini Live | [Gemini Live][M] | PCM conversion, interruption and local functions, with optional checkpoint resume | gemini-4-live | test_providers_additional, test_unified_providers | OFFLINE VERIFIED | NOT RUN | See F33 for resumption bounds. |
| F24 | xAI Grok Voice | [Grok][X] | Native PCMU, voice/model, server VAD, tool/termination and usage events | `grok-voice-3.0` | `test_providers_additional` | OFFLINE VERIFIED | NOT RUN | Only documented and tested profile options are accepted. |
| F25 | Data Actions OAuth and catalog | [Genesys Data Actions][D] | OAuth token lifecycle and approved schema snapshots | `[data_actions]`, configured region and tools | `test_integrations` | OFFLINE VERIFIED | NOT RUN | Config-backed schemas and typed validation; no dynamic arbitrary catalog. |
| F26 | Data Actions execution | [Genesys Data Actions][D] | No automatic retry of POST, bounded projected results | Approved static IDs and fields | `test_integrations` | OFFLINE VERIFIED | NOT RUN | Default off; mock API only. |
| F27 | MCP registration and discovery | [MCP streamable HTTP][T] | Pinned egress, closed registered schemas and exact profile grants | [mcp] and named tools | test_integrations, test_audiohook | OFFLINE VERIFIED | NOT RUN | Current and legacy MCP plus loopback. Public pin/TLS retains owner verification. |
| F28 | MCP invocation | [MCP streamable HTTP][T] | Approved tools execute locally and return only configured fields | Automatic approval per alias and per-profile grants | test_integrations, test_audiohook | OFFLINE VERIFIED | NOT RUN | Read-only synthetic fixtures for first evaluation. |
| F29 | Provider built-in web search | [Grok][X] | Optional Grok-native search with explicit domain allowlist | `grok_web_search_domains` in the Grok multi-provider profile | `test_providers_additional`, `test_configuration` | OFFLINE VERIFIED | NOT RUN | Disabled in the OpenAI baseline. Billable on real provider sessions and requires separate data approval. |
| F30 | Conversation summary | [Provider capabilities][V] | Optional summary from approved terminal function on tool-capable profiles, plus OpenAI Realtime text fallback | summaries and summary_instructions | test_audiohook, test_providers | OFFLINE VERIFIED | NOT RUN | Voice-only modes or absent/invalid text omit the field. Phonic post-call analysis is separate. |
| F31 | Completion summary | [Call Audio Connector][C] | Bounded local completion result when summaries enabled | `COMPLETION_SUMMARY` | `test_audiohook` | OFFLINE VERIFIED | NOT RUN | Fixed outcome instead of untrusted free-form call result. |
| F32 | Token and duration outputs | [Provider capabilities][V] | Provider counters, duration and missing optional fields | `usage` and Architect String outputs | `test_audiohook`, provider tests | OFFLINE VERIFIED | NOT RUN | Unavailable metrics are omitted. |
| F33 | Gemini Live Session Resumption | [Gemini checkpoints][GR] | One reconnect from a usable server checkpoint on GoAway or recoverable close | gemini_resume | test_unified_providers | OFFLINE VERIFIED | NOT RUN | No audio/tool replay. Unusable checkpoint or a second failure takes Failure. |
| F34 | Logging and usage debugging | [Genesys security][G] | Redacted profile, setup, first audio, tools, usage, outcome and cleanup fields | deployment.debug and bounded Compose logs | test_audiohook, unified container smoke | OFFLINE VERIFIED | NOT RUN | No audio, transcripts, headers, prompts or credentials in logs. |
| F35 | GPT-Live application-owned function tools | [GPT-Live delegation][GL] | Approved local execution with correlated Responses output items and bounded continuation | Managed backend and named tools or call controls | test_unified_providers, test_audiohook | OFFLINE VERIFIED | NOT RUN | Managed Responses transport executes custom functions through the app. Voice-only mode remains available. |

Phonic adds a sixth adapter to the original 35 requirements. Its configuration, native PCMU, interruption, local functions and bounded reconnect are offline verified with test_unified_providers. [Provider capabilities][V]

[G]: https://yeticms-api.genesys.cloud/assets/gc-dev-center/devapps/audiohook/security.md
[P]: https://developer.genesys.cloud/devapps/audiohook/patterns-and-practices#connection-probe
[A]: https://developer.genesys.cloud/devapps/audiohook/protocol-reference
[C]: https://help.genesys.cloud/articles/call-audio-connector-action/
[U]: https://www.itu.int/rec/T-REC-G.711
[O]: https://developers.openai.com/api/docs/guides/realtime-conversations
[L]: https://developers.openai.com/api/docs/guides/voice-websockets
[E]: https://elevenlabs.io/docs/eleven-agents/guides/openai-realtime-compatibility
[M]: https://aistudio.google.com/docs/live-api/capabilities
[X]: https://docs.grok.com/developers/model-capabilities/audio/speech-to-speech
[D]: https://developer.genesys.cloud/devapps/data-actions/
[T]: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
[V]: PROVIDER_CAPABILITIES.md
[I]: ARCHITECT_QUICKSTART.md
[GR]: https://aistudio.google.com/docs/live-api/session-management
[GL]: https://developers.openai.com/api/docs/guides/live-delegation
