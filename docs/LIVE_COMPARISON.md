# Six-provider DEV comparison

The owner runs this plan in the existing Genesys Sandbox with synthetic callers, separately approved keys and spend limits. Verify the signed probe and paths, use one flow and one connector, and start with tools and summaries off. Record the approved archive SHA, image ID, model/voice, UTC window, locale, test count, duration and price-source date in the [comparison sheet](LIVE_COMPARISON.csv). Stop at the approved call, timeout or spend cap.

Use the [Architect profile examples](ARCHITECT_QUICKSTART.md). Run OpenAI Realtime, ElevenLabs Realtime, OpenAI GPT-Live, Gemini Live, Grok Voice, then Phonic. Keep one synthetic request, microphone, test number, routing, and comparable voice and VAD settings where the provider allows it.

| Case | Synthetic script and evidence |
| --- | --- |
| S1 · normal | Ask “What are the lab opening hours?” Supply the same synthetic opening-hours prompt to each profile. Ask the assistant to finish. Record returned result, audio on both legs and cleanup. |
| S2 · interruption and multilingual | Interrupt the first long answer with “Actually, say only the day.” Repeat once in an approved second locale. Score turn-taking and speech understanding and record whether queued audio stopped. |
| S3 · tools | Enable only approved read-only fixtures. Ask for the two synthetic lookup values exposed through a test Data Action and an MCP tool. Record each result, count and elapsed time. Repeat with summaries enabled if approved. |
| S4 · handoff | Ask “Please transfer me to a person.” Check the String flag and the dedicated Architect test queue. Record handoff, failure fallback and cleanup. |
| S5 · unavailable profile | Select a profile with no key in a separate disposable config. Record the Architect Failure path and confirm a configured provider still works. |

Use this base prompt for each S1–S4 profile. “You are the synthetic lab receptionist. The lab is open Monday to Friday, 09:00 to 17:00. Give short replies. Finish on request and route a request for a human to the test queue using approved functions.” Keep recorded evidence free of raw audio, transcripts, headers and identifiers.

**Measured** fields include provider connection latency and elapsed time to first audio from redacted debug, device-observed response delay if measured separately, outcomes, errors, cleanup, tool durations and provider-reported usage. Leave unsupported counters empty. Estimate cost from the provider's current rate and its reported unit. For Phonic record the applicable rate per conversation minute. [Phonic pricing](https://phonic.ai/pricing)

**Engineer ratings** use 1–5 for naturalness, conversational quality, understanding, turn-taking, barge-in and multilingual behavior. Note codec or feature differences in the same row. Timing collected by the bridge measures its own boundary. Add a separate observation for what the caller actually hears.
