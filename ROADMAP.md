# Roadmap

## Stage 00 · Bootstrap and technical discovery

Delivered 2026-12-09. Freeze the upstream evidence, inspect the bridge and provider adapters, assess security, define the Architect contract, design deployment and establish the test gates. See the [upstream audit](docs/UPSTREAM_AUDIT.md).

## Stage 01 · LOCAL implementation and conformance

The owner approved an independent reimplementation based on official specifications. Stage 01 now includes all five adapters, optional integrations, security qualification, packaging and public-release preparation. Reusing the audited upstream requires documented permission.

1. Select the specification/profile and local fixture sources. Verify URI composition, signed request components, probe cases and the Audio Connector open/close state machine against official evidence. Agree the Architect contract with the flow owner.
2. Implement the Python 3.12 LOCAL bridge with one allowed organization, one controlled connector ID, PCMU 8 kHz external audio, a fake realtime peer, bounded queues and deadlines, and an authenticated pre-upgrade admission path. Keep provider credentials and public network use outside the local tests.
3. Implement fixed outcome and error codes, explicit lifecycle cleanup and content-free logs and metrics. Keep model parameters server-side and optional tools disabled. Exercise successful completion, failure and escalation with local fixtures.
4. Prepare the OpenAI Realtime adapter against synthetic event fixtures. Qualify the dependency lock and local container using the [test strategy](docs/TEST_STRATEGY.md). Capture dependency and image scans and resolve release blockers.

Exit requires reproducible offline evidence, review of open security risks, agreement on wire behavior and flow fallback, and a release candidate that can run with egress disabled and disposable credentials. No public hostname or provider calls are needed for Stage 01.

The OpenAI milestone has its own review and deployment artifacts. Complete the other adapter and integration fixtures separately. Use the parity register to track unavailable provider features and behavior still to implement. [Feature parity](docs/FEATURE_PARITY_MATRIX.md)

## Stage 02 · Authorized DEV integration

Entry requires separate approval for Proxmox, Cloudflare exposure, Genesys DEV integration and Architect changes, plus provider use, spend and synthetic data handling. Complete the pre-publication gates before adding the public route.

1. Confirm the dedicated DEV VM, tunnel hostname, egress, secret custody, expiry and rollback owners. Run private VM health and lifecycle checks before enabling an approved public route.
2. Verify signed handshake preservation through the tunnel with synthetic credentials and controlled clients before Genesys activation. Confirm the actual probe and one DEV Architect action use the intended paths and credential profile.
3. Run only the agreed OpenAI Realtime smoke cases from [Test strategy](docs/TEST_STRATEGY.md). Record sanitized timings, outcomes, errors, transport/media behavior and budget usage. Stop at the agreed cap or failure threshold.
4. Close the window by removing or disabling the DEV route and reverting the authorized flow/integration if required. Record residual risks and whether to proceed with another provider in a later decision.
