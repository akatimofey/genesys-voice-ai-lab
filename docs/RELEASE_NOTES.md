# v0.1.0-alpha.1 · experimental alpha

One Docker image and Compose service contain OpenAI Realtime, ElevenLabs Realtime, GPT-Live, Gemini Live, Grok Voice and Phonic. A signed AudioHook call selects an allowlisted server profile. The earlier OpenAI-only artifact is a retained milestone. [Deployment](DEPLOYMENT_PLAN.md) · [Architect handoff](ARCHITECT_QUICKSTART.md)

- Phonic adds native telephony audio, local WebSocket tools and bounded reconnect. The Phonic account must have a WebSocket agent and approved project key.
- Gemini F33 resumes from one usable checkpoint without replay. GPT-Live F35 executes approved functions in the application and returns outputs through the managed Responses path. [Functional parity](FEATURE_PARITY_MATRIX.md)
- Profiles choose provider, model, voice, locale, persona and approved options per call. Profiles without keys are unavailable individually. Tool grants and summaries are off in the initial comparison profiles.
- Offline verification passed 119 tests and 14 subtests, plus 11 isolated Compose smoke checks with synthetic credentials and media. These checks cover six profile selections in local fake mode. Provider transports were tested separately against fixtures. Live testing is pending for all six adapters. Start with OpenAI Realtime and ElevenLabs Realtime after the signed ingress and Genesys activation checks. [DEV comparison](LIVE_COMPARISON.md)
- The pinned Python 3.12 slim Trixie base and dependency lock are retained. The image scan recorded 0 Critical and 47 High binary-package findings across 11 CVEs. This release offers Apache-2.0 project source and builds the image locally from the exact Git tag. [Ubuntu installation, upgrade and rollback](DEPLOYMENT_PLAN.md#install-the-tag-on-ubuntu-server-2404-lts)

## Known Lab Limitations

This independent community project is an experimental engineering lab for synthetic Genesys Sandbox calls. Provider behavior, audio quality, entitlement and billing require the planned DEV checks. GPT-Live's primary socket offers partial local interruption control. Summaries, scripted farewell and usage differ by adapter. Production hardening, scalability, compliance, data residency and retention, corporate certification, isolation, recovery, availability and backups belong to a separate client or production assessment. [Provider capabilities](PROVIDER_CAPABILITIES.md)
