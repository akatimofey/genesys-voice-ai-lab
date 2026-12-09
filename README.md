[English](README.md) · [Українська](README.uk.md) · [Русский](README.ru.md)

<img src="assets/banner.svg" alt="Genesys Voice AI Lab, bidirectional voice bridge" width="880">

# Genesys Voice AI Lab

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB) [![Release status alpha candidate](https://img.shields.io/badge/release-alpha%20candidate-8250DF)](docs/RELEASE_NOTES.md)

An independent, single-worker speech-to-speech bridge for Genesys Cloud CX Audio Connector. The project is unaffiliated with Genesys. It uses signed AudioHook v2, 8 kHz external PCMU, and a server-selected realtime voice provider. The first DEV candidate targets OpenAI Realtime. External integrations and deployment need explicit approval.

## Architecture and providers

```mermaid
flowchart LR
  G[Genesys Cloud DEV] -->|Signed AudioHook v2 over WSS| B[Lab bridge]
  B <-->|Realtime audio and tool events| P[Selected provider]
  B -->|String outcomes| A[Architect routing]
  B -. optional approved tools .-> T[Data Actions or MCP]
```

| Profile | Model under review | Media path |
| --- | --- | --- |
| OpenAI Realtime | `gpt-realtime-2.1` | Native PCMU |
| OpenAI GPT-Live | `gpt-live-1.1` | Native PCMU on the separate Live transport |
| ElevenLabs Realtime | `eleven_realtime_v1_mini` | PCMU or configured PCM24 conversion |
| Google Gemini Live | `gemini-4-live` | PCM16 input and resampled 24 kHz output |
| xAI Grok Voice | `grok-voice-3.0` | Native PCMU |

See exact tested capabilities, optional fields and gaps in [Provider capabilities](docs/PROVIDER_CAPABILITIES.md) and [Feature parity](docs/FEATURE_PARITY_MATRIX.md). The optional integration registry validates schemas, projects approved response fields and denies unregistered tool requests. [Tool integrations](docs/TOOL_INTEGRATIONS.md)

## Local quickstart

Install Python 3.12 and [uv](https://docs.astral.sh/uv/). In PowerShell 7 from the project directory, create disposable synthetic credentials, start the fake profile, and wait for `GET /readyz` to return `200`.

```powershell
uv sync --locked
$fixture = ./scripts/New-LocalFixture.ps1 | Select-Object -Last 1
$env:PYTHONPATH = 'src'
uv run --locked python -m voice_ai_lab --config (Join-Path $fixture 'host.toml')
```

In another terminal, with the same `PYTHONPATH`, run `uv run --locked python scripts/synthetic_smoke.py --config .tools/local-smoke/host.toml`. Run the test suite with `uv run --locked pytest`. A restricted Windows shell may need an authorized private temporary directory for pytest. Commands for Linux and isolated Compose are in the [English guide](docs/en/GUIDE.md). [Release notes](docs/RELEASE_NOTES.md)

## Deployment and Architect

Start with `config/local.example.toml` to qualify the fake service in the default egress-isolated Compose network. For a separately approved DEV lab, mount a copy of `config/openai-dev.example.toml` with approved values from a private runtime directory and use both Compose files. The container runs as UID/GID 10001, with loopback-only host publishing, bounded resources and an immutable filesystem. Keep authentication, readiness and any metrics behind the trust boundary. [Deployment plan](docs/DEPLOYMENT_PLAN.md)

Prepare the inbound Architect action with `wss://<approved-dev-host>/audiohook`, Connector ID `lab-openai`, and String outcomes. Architect owns the transfer and Failure paths. Test `complete_call` and `request_human` only in the approved synthetic call window. [Architect quickstart](docs/ARCHITECT_QUICKSTART.md) · [Protocol conformance](docs/PROTOCOL_CONFORMANCE.md)

## Security and known limitations

- Require the Genesys signing secret, pre-upgrade signature validation, an exact allowlisted route, organization/session binding and replay tracking. Keep restart readiness and clock synchronization under observation.
- Keep Data Actions, MCP and conversation summaries off for the first DEV profile. Configuration controls model/voice, any tool schema, remote origins and credentials. Scope logs to redacted status and counts. Keep private environment coordinates outside Git.
- Provider account access, actual Genesys probe URI, signed Cloudflare passage and real call quality remain unverified. Read the [security evidence and gates](docs/SECURITY_AUDIT.md) and [troubleshooting guide](docs/en/GUIDE.md#troubleshooting).

[Roadmap](ROADMAP.md) · [Release notes](docs/RELEASE_NOTES.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Provenance](docs/PROVENANCE.md)
