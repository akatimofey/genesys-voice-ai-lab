# Test strategy

Status as of 2026-12-09. Stage 00 established the source snapshot and statically reviewed the available tests and contract. The following qualification is planned. Use original synthetic fixtures and the approved test programs appropriate to their licenses. Retain revision, environment, tool/lock versions, UTC timestamps, filters and sanitized result for each run.

## Stage 01 · LOCAL, no remote access

Run the independently authored service on loopback only with egress disabled, disposable credentials and a controllable fake Genesys client and fake OpenAI Realtime server. Record tests on Python 3.12 and check the locked container build on the target Linux architecture. Verify [Genesys security](https://yeticms-api.genesys.cloud/assets/gc-dev-center/devapps/audiohook/security.md), [connection probe](https://developer.genesys.cloud/devapps/audiohook/patterns-and-practices#connection-probe) and [protocol reference](https://developer.genesys.cloud/devapps/audiohook/protocol-reference) behavior against authorized public fixtures or independent vectors.

| ID | Coverage and pass evidence |
| --- | --- |
| L01 · Signed admission | Verify a permitted signed upgrade and rejection of missing, incorrect, ambiguous, stale or repeated authentication fields, wrong path/host or organization, and signed header/open metadata mismatches. Rejections never allocate a provider session. Log only reason codes. |
| L02 · Activation fixture | Confirm `opened` includes one offered media descriptor and requested language capabilities. Handle synthetic frames and `ping`/`pong`, then client `close`, server `closed`, and local release. Verify documented probe deadlines (connection, `opened` and `closed` each under 5 s, `pong` under 2 s) against the reference. Assert zero provider sessions. |
| L03 · Call media | Verify an external-channel PCMU 8 kHz offer is echoed, binary frames go in both directions, and deterministic fixture duration matches expected bytes at 8,000 bytes/s. Unsupported format/channel, invalid JSON/version/state, repeated open, out-of-order sequences, oversized frames and early audio fail predictably under bounded deadlines. |
| L04 · OpenAI protocol fixture | Verify setup events, selected codec and profile, event/usage mapping, scripted speech, bounded provider connection and queueing, and provider error handling. Inject interruption with buffered frames. Assert stale audio is not played and the truncate request uses playback position with documented tolerance. |
| L05 · Action contract | With case-sensitive string outputs, verify resolved, requested escalation, malformed/missing result, availability failure and caller hang-up. Confirm a completed server disconnect completes the Genesys `close`/`closed` exchange and provider failure uses the protocol error path. Exercise two concurrent fake sessions and ensure audio, state, credentials and outcomes stay isolated. |
| L06 · Capacity and teardown | Measure the configured admission ceiling and queue high-water mark with withheld reads, interrupted sessions and provider stalls. Verify bounded memory/queue growth, no leaked session permits/tasks or sockets after repeated runs, and bounded cancellation on SIGTERM. Run health and drain checks without AI egress. |
| L07 · Data boundary | Confirm extras in the input contract fail validation and no external tools, prompt overrides or data/file capture are enabled. Verify logs contain no configured test sentinel values for credentials, headers, raw conversation events, ANI/DNIS, transcript or audio. Test log rotation and retain only sanitized summaries. |
| L08 · Dependency and container | Verify hash-locked versions on Python 3.12, base and app digests and non-root identity. Scan the resolved dependency set and built image. Record the advisory source and date, impact, decisions and remediation. Confirm loopback binding, resource limits and process health locally. |

Keep offline synthetic tests runnable independently of network, provider account and Architect access. Use concurrency tests to qualify deployment limits. Require zero critical gate failures, reproducible artifacts and review of residual risks before public routing.

## Stage 02 · Authorized DEV only

Use the [Deployment plan](DEPLOYMENT_PLAN.md) and [Architect contract](ARCHITECT_CONTRACT.md). Confirm DEV tenant and queue, platform access, owner-approved synthetic data policy and provider budget caps before any Genesys or paid-provider test. Schedule one simultaneous call, up to three short calls in the initial window, and an owner-approved duration, spend cap and stop condition. The tests below are ordered so early failures can stop the run before provider traffic.

| ID | Coverage and pass evidence |
| --- | --- |
| D01 · Private VM and tunnel | Verify local port/host isolation and healthy restart. After limited public route approval, verify certificate, approved WSS paths and signed target/header preservation with a synthetic client and fake provider. Verify off-path rejection, tunnel timeout behavior and cleanup after interruption. |
| D02 · Activation and wire profile | With authorization for Genesys DEV, record sanitized actual activation and call route shapes, signed profile, media offer and integration result. Require successful activation with zero provider calls. If the route or signature profile differs from the verified design, close the public route and resolve before calling. |
| D03 · DEV normal completion | One synthetic test call with approved OpenAI Realtime model/voice. Confirm intelligible input and output, codec, `"false"` branch, normal close and no residual tasks. Record first-audio timing, queue depth, per-call usage and realized configured budget controls. |
| D04 · DEV escalation | One synthetic caller asks for a human and interrupts an ongoing response. Verify barge-in, handoff after completed session and transfer to the named DEV queue. Verify the transferred party receives no raw bot summary. |
| D05 · DEV failure | Use one approved controlled provider-unavailable case without removing verification. Confirm action Failure and the fallback destination or safe disconnect. Check that logs exclude content and identifiers and the session fully releases. |

At the end, record calls attempted, provider requests, exact pass/fail per case, follow-up owner and rollback state. Stop on any authentication, routing, data handling or spend gate violation. Remove the public route and revert the DEV configuration if required by the approval. Stage 00 generated no runtime results or measurements.
