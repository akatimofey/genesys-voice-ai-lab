# Upstream audit

## Snapshot and method

| Field | Verified value |
| --- | --- |
| Public repository | [DOAGenesys/Speech_to_Speech_agents-AudioConnector](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector) |
| Default branch | `main`, verified by `git ls-remote --symref` and public repository metadata |
| SHA | [87f3a3f64d4b7dc8b4572796afab275c4cb8550d](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/commit/87f3a3f64d4b7dc8b4572796afab275c4cb8550d) |
| Commit time | Author and committer timestamps both `2026-10-21T09:25:32+02:00` (`07:25:32Z`) |
| Snapshot obtained | 2026-12-09 (Europe/Warsaw), public Git and GitHub REST metadata only |
| Method and scope | Fetched a shallow inspection copy outside the lab and verified HEAD. Inventoried 23 tracked files and statically examined the bridge, configuration, adapters, tool handling, Architect YAML and test runner. The lab received only original analysis and design. |

## License status

**Blocker for upstream reuse or modification.** GitHub REST metadata returned `license: null`. The pinned tree has no `LICENSE`, `COPYING` or `NOTICE` file, and the reviewed README and source headers provide no project-wide grant. Preserve the SHA for audit and obtain documented permission if the owner elects to reuse any code, flow export or tests. The alternative awaiting owner approval is independent implementation using public official specifications and independently written fixtures. [GitHub licensing guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)

## Runtime and dependency evidence

The README claims Python 3.10+ and `.python-version` selects `3.12`. The project has no package metadata declaring `Requires-Python`. Treat 3.10+ as an upstream claim. The lab targets Python 3.12, whose standard library still includes `audioop`. The environment's Python launcher listed 3.13 and 3.15 at inspection time. No dependency set was installed or resolved. [Pinned README](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/blob/87f3a3f64d4b7dc8b4572796afab275c4cb8550d/README.md) · [Python audioop lifecycle](https://docs.python.org/3/library/audioop.html)

| Direct requirement at pinned SHA | Role |
| --- | --- |
| `websockets>=14.0,<17.0` | Ingress server and most provider sockets |
| `python-dotenv>=1.0.0` | Local environment loading |
| `httpx>=0.27.0` | Optional Genesys OAuth/Data Actions and provider HTTP requests |
| `google-genai>=2.31.0` | Gemini Developer API SDK |
| `soxr>=1.0.0` | Band-limited streaming resampling |
| `numpy>=1.26.0` | Resampler PCM buffers |
| `audioop-lts>=0.2.2` on Python `>=3.13` | Compatibility for μ-law/PCM operations |

The manifest is version-ranged with no transitive lock, hashes or build provenance. The `websockets` range excludes version `17.4`, which fixes a published availability advisory. Stage 01 needs an independently resolved, fixed Python 3.12 dependency set and a scan of the actual lock and image. [Pinned manifest](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/blob/87f3a3f64d4b7dc8b4572796afab275c4cb8550d/requirements.txt) · [Maintainer security changelog](https://websockets.readthedocs.io/en/latest/project/changelog.html) · [Security audit](SECURITY_AUDIT.md)

## Repository map

| Paths | Role |
| --- | --- |
| `oai_middleware.py`, `audio_hook_server.py` | Entrypoint, HTTP validation, per-WebSocket AudioHook handler |
| `voice_client_base.py`, `openai_client.py`, `gpt_live_client.py`, `elevenlabs_client.py`, `gemini_client.py`, `grok_client.py` | Shared per-call state and five provider adapters |
| `genesys_actions.py`, `call_control.py`, `mcp_tools.py` | Optional Data Actions/client credentials, call outcomes and tool definition parsing |
| `config.py`, `rate_limiter.py`, `utils.py` | Environment configuration, on-wire message/audio pacing, codecs and utility functions |
| `.env.local.example`, `.gitignore`, `.python-version`, `requirements.txt` | Configuration examples and dependency/runtime declarations |
| `architect/` | One Archy YAML source and one Architect `.i3InboundFlow` export of an inbound voice flow. Reviewed YAML mappings statically and inventoried the export. No import or published version to compare. |
| `tests/smoke_test_vendors.py` | Standalone offline runner using local fakes and loopback WebSockets |
| `README.md`, `websockets_docs.md` | Usage notes and WebSocket library notes |

The pinned tree has no Compose or Dockerfile, dependency lock, CI workflow or end-to-end live harness. [Pinned tree](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/tree/87f3a3f64d4b7dc8b4572796afab275c4cb8550d)

## Available tests and known issues

- The source registers eight async smoke cases. Five exercise individual adapters with mock WebSocket/HTTP transports or a fake Google SDK. Three exercise an AudioHook-to-Grok fake round trip, vendor selection and a local middleware handshake/close. Test registration and scenarios are static evidence. No upstream code or tests were executed in Stage 00. [Pinned test runner](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/blob/87f3a3f64d4b7dc8b4572796afab275c4cb8550d/tests/smoke_test_vendors.py#L1079-L1108)
- The public issue query returned one open issue, `#21`, about a WebSocket handshake rejected as an invalid HTTP request. The report mentions EOF. No issue comments or confirmed cause appeared in the public record at discovery. Treat it as a symptom to distinguish from signature, route and media failures in the lab. [Issue #21](https://github.com/DOAGenesys/Speech_to_Speech_agents-AudioConnector/issues/21)
- Audit findings include missing request-signature/replay/organization controls, verbose header and payload logging, mutable per-call provider/tool parameters, incomplete AudioHook state validation, and uncertain close and barge-in behavior. See [Architecture](ARCHITECTURE.md) and [Security audit](SECURITY_AUDIT.md) for traceable evidence and closure gates.

Snapshot scope is the pinned branch tip and the public issue metadata available on the check date. Provider compatibility and the effectiveness of mitigations are runtime questions. This audit grants no permission to reuse or deploy upstream.
