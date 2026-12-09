# Architect quickstart for the first DEV test

Prepare an inbound flow design while middleware qualification completes. Confirm the DEV organization, entitled Audio Connector integration, a dedicated test number and a staffed synthetic test queue with the owner. The engineer who owns Architect makes any approved tenant changes. [Genesys Call Audio Connector action](https://help.genesys.cloud/articles/call-audio-connector-action/) · [Integration settings](https://help.genesys.cloud/articles/configure-and-activate-audio-connector-in-genesys-cloud/)

| Field | Value for the first profile |
| --- | --- |
| Base Connection URI | `wss://<approved-dev-host>/audiohook` on port 443 |
| Connector ID | `lab-openai`. Confirm the actual concatenated path `/audiohook/lab-openai` and separate `/audiohook` probe with the operator. |
| Credentials | The integration owner supplies a unique API Key and nonblank client signing secret through approved storage. Give the flow author neither credential. |
| Inputs | `AI_VENDOR` = `openai`, optionally `LANGUAGE` = `en-US`. Omit model, voice and tool settings to use the approved server profile. |
| Success session outputs | `ESCALATION_REQUIRED` and `ESCALATION_REASON` as Architect `String`. Optional `CONVERSATION_DURATION` is seconds encoded as String. |
| Failure outputs | Map `errorType` and `errorMessage` to separate task-level Strings. Use a generic prompt or approved queue. |

Map exactly one `Call Audio Connector` action. For `"false"`, close normally. For `"true"`, use the approved Transfer to ACD branch with its own Failure path. An unset or unfamiliar result takes the fallback path. The essential example is [the original flow worksheet](../architect/first-dev-flow.md). No importable tenant export was verified.

After the owner approves the DEV window and provider budget, first verify activation without a provider call. Run one synthetic completion call, one escalation call and one induced provider-unavailable case as approved. Listen for both directions and barge-in. Record only sanitized timing and branch outcomes. Treat signed routing and activation as unverified until tested by the authorized operators. [Protocol status](PROTOCOL_CONFORMANCE.md) · [Test strategy](TEST_STRATEGY.md)
