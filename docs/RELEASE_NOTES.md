# v0.1.0-alpha.1 · release candidate

This candidate adds an independently authored Python 3.12 Audio Connector bridge, signed admission, synthetic qualification, provider adapters and restricted optional tools. The OpenAI deployment candidate is restricted to the OpenAI Realtime profile. The full candidate includes the additional adapters, Data Actions and MCP. [Provider capabilities](PROVIDER_CAPABILITIES.md) · [Feature parity](FEATURE_PARITY_MATRIX.md)

- First DEV profile uses one configured organization and connector, `gpt-realtime-2.1`, one allowed voice, 8 kHz PCMU, and local completion/escalation functions. Keep Data Actions, MCP, search and summaries disabled.
- Architect owns queue transfer and fallback. The original worksheet can be built in parallel. [Architect quickstart](ARCHITECT_QUICKSTART.md)
- Live signatures through the tunnel, account entitlement, call outcomes and any provider charges still require authorized DEV verification. Review [technical security gates](SECURITY_AUDIT.md) and [publication gates](PUBLICATION.md) before external activity.
- The final LOCAL regression passed 110 tests and 14 subtests. The Docker synthetic smoke passed. The image scan found 47 High Debian records and zero Critical. Image exposure and distribution remain gated on disposition of those records.
