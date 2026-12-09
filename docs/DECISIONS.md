# Decisions

## Stage 00 scope adopted from the brief

| ID | Decision | Rationale and effect |
| --- | --- | --- |
| D-01 | Document and audit in LOCAL. Plan for EU Ireland DEV only. | The lab target is a PoC. The Stage 00 boundary excludes remote operation and implementation. |
| D-02 | The Architect engineer owns the flow. | Middleware publishes the typed wire contract and outcomes. Architect owns prompts after the action, the transfer destination, fallback and hang-up behavior. |
| D-03 | Start qualification with OpenAI Realtime. | Stage 01 exercises a fake provider. Stage 02 may use one approved model and voice with synthetic content. The [provider review](ARCHITECTURE.md#provider-adapters-and-model-verification) provides the documented candidate and drift items. |
| D-04 | Hold reuse of the pinned upstream and its Architect exports. | No license or reuse grant was identified. Every subsequent use must follow the chosen provenance path. [Upstream audit](UPSTREAM_AUDIT.md) |

## Decisions awaiting owner confirmation

| ID | Proposed choice | Confirmation and gate |
| --- | --- | --- |
| D-05 | Independently author the bridge and tests from official specifications. | Approved for LOCAL work in the implementation brief. Upstream reuse remains held. |
| D-06 | Require the signed Genesys profile, one approved integration/organization, one worker, bounded resources, and content-free telemetry. Keep Data Actions, MCP, search and summaries out of the first call. | Accept the [security baseline](SECURITY_AUDIT.md) and data scope. Security acceptance requires test evidence before public exposure. |
| D-07 | Use the proposed [Architect contract](ARCHITECT_CONTRACT.md) with one fixed Connector ID, explicit string outcomes and an Architect-owned fallback. | Align with the Architect engineer. Confirm DEV entitlement, approved number and queue, authorized operator, path composition and activation behavior before DEV calls. |
| D-08 | Use one dedicated VM with local Compose and a named Cloudflare Tunnel. | Approve the DEV hostname/zone, Cloudflare TLS/data path, trusted VM scope, credential custody, retention, backup/restore and rollback owners. Deployment and route publication have separate operational gates. |
| D-09 | Use `gpt-realtime-2.1` with native PCMU and one approved voice, with a timed and capped DEV trial. | Confirm account entitlement, permitted processing, model/voice, budget, call duration/count, test window and stop conditions before enabling live provider access. |
| D-10 | Perform Genesys activation, flow publication, dialing and rollback only in an authorized DEV change window. | Confirm actions and owners with the checklist in [Test strategy](TEST_STRATEGY.md). No Stage 02 action is authorized by approval of Stage 01. |
