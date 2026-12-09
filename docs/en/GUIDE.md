# Genesys Voice AI Lab operator guide

[English](GUIDE.md) · [Українська](../uk/GUIDE.md) · [Русский](../ru/GUIDE.md)

## Overview

The lab connects Genesys Cloud CX Audio Connector to real-time speech providers through one Python service. Start with the LOCAL synthetic provider. Use the OpenAI DEV Sandbox profile for the first authorized call, then qualify other providers individually.

## Features and providers

- The AudioHook engine handles signed WebSocket admission, activation probes, PCMU at 8 kHz, bidirectional streaming, pause and resume, barge-in, and session teardown.
- The adapter layer includes OpenAI Realtime, OpenAI GPT-Live, ElevenLabs Realtime, Google Gemini Live, and xAI Grok Voice. Tool calling, interruption, audio formats, and usage reporting vary by adapter. The GPT-Live primary connection currently exposes audio and measured voice seconds without the lab's function catalog.
- OpenAI Realtime is the first DEV candidate. Data Actions, MCP, and summaries are disabled in that profile. The multi-provider profile may enable approved tools and eligible summaries separately. [Tool integrations](../TOOL_INTEGRATIONS.md)

## Architecture

An authenticated AudioHook connection belongs to one approved Genesys organization and one configured route. The session negotiates mono PCMU at 8 kHz, and the adapter converts audio only where needed. Optional tools run through a server-side registry. Architect handles routing after the connector returns its outcome. An activation probe completes without opening a provider session. [Architecture](../ARCHITECTURE.md)

## Installation and LOCAL start

Use Python 3.12 and uv. PowerShell 7 runs the synthetic fixture generator on Windows and Linux. Run the following in the repository root.

~~~powershell
uv sync --locked
./scripts/New-LocalFixture.ps1
$env:PYTHONPATH = 'src'
./.venv/Scripts/python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

On Linux, use PowerShell 7 to create the fixture and the shell to start the service.

~~~bash
uv sync --locked
pwsh -NoProfile -File ./scripts/New-LocalFixture.ps1
PYTHONPATH=src uv run --locked python -m voice_ai_lab --config .tools/local-smoke/host.toml
~~~

The generator creates random synthetic signing material and writes separate host and container configurations. It expects a new directory. Pass `-Directory` for another disposable run. Keep generated files outside Git. Check process health with `curl http://127.0.0.1:8080/healthz` or `(Invoke-WebRequest http://127.0.0.1:8080/healthz).Content` in PowerShell. Run `uv run --locked pytest -p no:cacheprovider` for synthetic protocol and adapter tests.

## Configuration

Copy the example for the intended environment into an operator-owned directory. Start with [LOCAL configuration](../../config/local.example.toml) or [OpenAI DEV configuration](../../config/openai-dev.example.toml). Set the approved authority, organization ID, exact route, locale, and provider profile. Leave real keys in approved storage and point the configuration at read-only secret files. In LOCAL, use only the generated synthetic fixture. To check file configuration, add `--check-config` to the host start command. Connectivity, signed requests, and provider access have separate checks.

## Docker deployment

Set `LAB_STATE_DIR` to the directory containing `active.toml` and `secrets/`. Grant the container identity `10001:10001` only the access needed to read the mounted files. On LOCAL Compose, use the synthetic fixture. The default internal network keeps service egress closed. The tested Docker runtime also blocks host forwarding on that network, so run the checks inside the container.

~~~bash
LAB_STATE_DIR="$PWD/.tools/local-smoke" docker compose up --build
~~~

On PowerShell, set `$env:LAB_STATE_DIR = (Resolve-Path .tools/local-smoke).Path` before running `docker compose up --build`. In a second terminal with the same `LAB_STATE_DIR`, use the following commands. The synthetic smoke script runs from standard input because the container's filesystem is read-only.

~~~powershell
docker compose exec -T bridge python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status)"
Get-Content -Raw scripts/synthetic_smoke.py | docker compose exec -T bridge python - --config /etc/voice-ai-lab/active.toml
~~~

On Linux, use the same health command and run the smoke script with shell redirection.

~~~bash
docker compose exec -T bridge python - --config /etc/voice-ai-lab/active.toml < scripts/synthetic_smoke.py
~~~

Use the DEV override only after the owner approves network access, provider spend, DEV credentials and organization, and the test window. Point `LAB_STATE_DIR` at the approved DEV directory first.

~~~bash
docker compose -f compose.yaml -f compose.dev.yaml up --build
~~~

The DEV deployment plan places authorized WSS/TLS ingress in front of the loopback origin. Keep health and readiness private. Verify that the proxy preserves the signed authority and request target, and that recovery and egress operate as approved. [Deployment plan](../DEPLOYMENT_PLAN.md)

## Architect integration

The Architect engineer owns the flow and test routing. For an approved DEV integration, configure Base Connection URI `wss://<dev-hostname>/audiohook` and a Connector ID matching the configured route suffix, such as `lab-openai`. Confirm activation and call paths in the tenant before publishing. Use the signed flow with synthetic content and map `ESCALATION_REQUIRED` and `ESCALATION_REASON` as String outputs. Treat `"true"` as the approved handoff branch and `"false"` as normal completion. Handle missing output and connector failure with the approved fallback. Map `CONVERSATION_DURATION` only for diagnostics, since it reports received audio seconds. [Architect contract](../ARCHITECT_CONTRACT.md) · [Genesys Call Audio Connector](https://help.genesys.cloud/articles/call-audio-connector-action/)

## Security

Use synthetic media and values. The service verifies the signed organization and session, timestamps, and nonce before provider allocation. Keep the Audio Connector credentials separate from provider and Data Action credentials. Leave external tools and extra model requests disabled for the first call. Use bounded, content-free telemetry and protect operator logs and secret files. [Security audit](../SECURITY_AUDIT.md)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Startup fails | Check the profile, required secret mounts and permissions, authority, route, and port. Run `--check-config` locally. |
| Upgrade gets 401 | Compare the externally signed host and exact path, approved organization, credential files, and clock synchronization. |
| Activation succeeds but provider audio fails | Verify the entitled DEV model and voice, outbound TLS, and the negotiated media in the authorized test. |
| Transfer or completion falls back | Check String output mapping, failure branches, and the Architect-owned test queue. |

## Limitations

This is a lab alpha candidate. LOCAL tests use synthesized media, mock peers, and a loopback MCP server. Real tenant activation and speech interoperability, published ingress, provider account entitlements, and container runtime qualification require their own evidence. Some provider features have no compatible transport or usage field, and unavailable usage is omitted from output. Public distribution requires the owner's provenance approval and license choice.
