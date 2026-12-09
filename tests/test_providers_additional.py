import base64
import json
import struct
import unittest
from unittest.mock import patch

import httpx

from test_providers import FixtureSocket, delta, paired_format, profile
from voice_ai_lab.contracts import Audio, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone, Usage
from voice_ai_lab.providers import create_provider
from voice_ai_lab.providers.elevenlabs import ElevenLabsProvider, mint_secret
from voice_ai_lab.providers.gemini import GeminiLiveProvider
from voice_ai_lab.providers.gpt_live import GPTLiveProvider
from voice_ai_lab.providers.grok import GrokVoiceProvider
from voice_ai_lab.providers.openai_realtime import OpenAIRealtimeProvider


class FinalizingLiveSocket(FixtureSocket):
    async def send(self, message):
        await super().send(message)
        if self.sent[-1]["type"] == "session.close":
            self.reply({"type": "session.closed", "reason": "close_requested", "usage": {"seconds": 2.0}})


class AdditionalProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_elevenlabs_mint_http_contract_and_redirect_rejection(self):
        requests = []
        client = httpx.AsyncClient

        def mock_response(request):
            requests.append(request)
            if len(requests) == 1:
                body = httpx.ByteStream(b'{"value":"fixture-ephemeral","expires_at":1}')
                return httpx.Response(200, stream=body)
            return httpx.Response(307, headers={"Location": "https://example.invalid/synthetic"})

        def mock_client(**options):
            self.assertFalse(options["follow_redirects"])
            self.assertFalse(options["trust_env"])
            return client(transport=httpx.MockTransport(mock_response), **options)

        with patch("httpx.AsyncClient", side_effect=mock_client):
            session = {"model": "eleven_realtime_v1_mini"}
            self.assertEqual(await mint_secret("fixture-key", session), "fixture-ephemeral")
            with self.assertRaisesRegex(ProviderError, "^provider_rejected$"):
                await mint_secret("fixture-key", session)
        self.assertEqual(len(requests), 2)
        self.assertEqual(str(requests[0].url), "https://api.elevenlabs.io/v1/convai/realtime/client_secrets")
        self.assertEqual(requests[0].method, "POST")
        self.assertEqual(requests[0].headers["xi-api-key"], "fixture-key")
        self.assertEqual(json.loads(requests[0].content), {
            "session": session, "expires_after": {"anchor": "created_at", "seconds": 600},
        })

    async def test_gpt_live_native_pcmu_and_monotonic_usage(self):
        socket = FinalizingLiveSocket()
        socket.reply({"type": "session.started", "session": {"audio": {"format": {"type": "audio/pcmu", "rate": 8000}}}})
        provider = GPTLiveProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("openai", "gpt-live-1.1", "marin"), ())
        self.assertEqual(socket.connection[0], "wss://api.openai.com/v1/live/sessions")
        session = socket.sent[0]["session"]
        self.assertEqual(session["model"], "gpt-live-1.1")
        self.assertEqual(session["audio"], {"format": {"type": "audio/pcmu", "rate": 8000},
                                             "output": {"voice": "marin"}})
        self.assertEqual(session["delegation"], {"type": "client"})
        await provider.send_audio(b"\xff")
        self.assertEqual(socket.sent[-1], {"type": "session.input_audio.append", "audio": "/w=="})
        socket.reply(
            {"type": "session.output_audio.delta", "delta": "/w=="},
            {"type": "session.usage.updated", "usage": {"seconds": 1.0}},
            {"type": "session.usage.updated", "usage": {"seconds": 0.9}},
            {"type": "session.usage.updated", "usage": {"seconds": 1.5}},
        )
        events = provider.events()
        self.assertEqual(await anext(events), Audio(b"\xff"))
        self.assertEqual(await anext(events), Usage({"TOTAL_VOICE_SECONDS": 1.0}))
        self.assertEqual(await anext(events), Usage({"TOTAL_VOICE_SECONDS": 0.5}))
        await provider.close()
        self.assertEqual(socket.sent[-1], {"type": "session.close"})
        self.assertTrue(socket.closed)
        await events.aclose()

    async def test_gpt_live_managed_reasoning_and_correlated_text_usage(self):
        socket = FinalizingLiveSocket()
        socket.reply({"type": "session.started", "session": {
            "audio": {"format": {"type": "audio/pcmu", "rate": 8000}},
            "delegation": {"type": "responses"},
        }})
        provider = GPTLiveProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        config = profile("openai", "gpt-live-1.1", "marin", max_output_tokens=192,
                         options={"gpt_live_backend_model": "gpt-6-luna", "gpt_live_reasoning_effort": "none"})
        await provider.start(config, ())
        session = socket.sent[0]["session"]
        backend = session["delegation"]["responses"]
        self.assertEqual(session["delegation"]["type"], "responses")
        self.assertEqual(backend["model"], "gpt-6-luna")
        self.assertEqual(backend["reasoning"], {"effort": "none"})
        self.assertEqual(backend["max_output_tokens"], 192)
        self.assertEqual(backend["tools"], [])
        self.assertEqual(backend["tool_choice"], "none")
        self.assertFalse(backend["parallel_tool_calls"])
        self.assertFalse(session["store"])
        completion = {
            "type": "response.event", "delegation_id": "delegation_1",
            "event": {"type": "response.completed", "response": {"id": "response_1", "usage": {
                "input_tokens": 84, "input_tokens_details": {"cached_tokens": 21}, "output_tokens": 31,
            }}},
        }
        socket.reply(
            {"type": "session.delegation.created",
             "delegation": {"id": "delegation_1", "response_id": "response_1", "target": "responses"}},
            {"type": "response.event", "delegation_id": "delegation_1",
             "event": {"type": "response.output_text.delta", "delta": "Synthetic backend text."}},
            completion,
            completion,
            {"type": "session.output_audio.delta", "delta": "/w=="},
        )
        events = provider.events()
        self.assertEqual(await anext(events), Usage({
            "TOTAL_INPUT_TEXT_TOKENS": 84, "TOTAL_INPUT_CACHED_TEXT_TOKENS": 21, "TOTAL_OUTPUT_TEXT_TOKENS": 31,
        }))
        self.assertEqual(await anext(events), Audio(b"\xff"))
        self.assertEqual(len(socket.sent), 1)
        await events.aclose()

    async def test_gpt_live_managed_reasoning_rejects_profile_and_unexpected_delegation(self):
        for options in (
            {"gpt_live_backend_model": "unapproved-model"},
            {"gpt_live_reasoning_effort": "low"},
            {"gpt_live_backend_model": "gpt-6-luna", "gpt_live_reasoning_effort": "high"},
        ):
            with self.subTest(options=options):
                socket = FixtureSocket()
                provider = GPTLiveProvider(connector=socket.connect)
                config = profile("openai", "gpt-live-1.1", "marin", options=options)
                with self.assertRaisesRegex(ProviderError, "^provider_configuration$"):
                    await provider.start(config, ())
                self.assertIsNone(socket.connection)

        socket = FinalizingLiveSocket()
        socket.reply({"type": "session.started", "session": {
            "audio": {"format": {"type": "audio/pcmu", "rate": 8000}},
            "delegation": {"type": "responses"},
        }})
        config = profile("openai", "gpt-live-1.1", "marin", options={"gpt_live_backend_model": "gpt-6-luna"})
        provider = GPTLiveProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        await provider.start(config, ())
        self.assertEqual(socket.sent[0]["session"]["delegation"]["responses"]["reasoning"], {"effort": "low"})
        socket.reply(*(
            {"type": "session.delegation.created", "delegation": {
                "id": f"delegation_{number}", "response_id": f"response_{number}", "target": "responses",
            }}
            for number in range(5)
        ))
        events = provider.events()
        with self.assertRaisesRegex(ProviderError, "^provider_rejected$"):
            await anext(events)

    async def test_elevenlabs_mints_scoped_secret_and_passes_pcmu(self):
        socket = FixtureSocket()
        minted = []

        async def mint(key, session):
            minted.append((key, session))
            return "fixture-ephemeral"

        socket.reply({"type": "session.created", "session": paired_format()})
        provider = ElevenLabsProvider(connector=socket.connect, secret_minter=mint)
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("elevenlabs", "eleven_realtime_v1_mini", "brian", max_output_tokens=250), ())
        self.assertEqual(len(minted), 1)
        key, session = minted[0]
        self.assertEqual(key, "fixture-key")
        self.assertEqual(session["model"], "eleven_realtime_v1_mini")
        self.assertEqual(session["max_response_output_tokens"], 250)
        self.assertEqual(session["audio"]["output"], {"voice": "brian", "format": {"type": "audio/pcmu"}})
        self.assertEqual(socket.connection, ("wss://api.elevenlabs.io/v1/convai/realtime",
                                             {"Authorization": "Bearer fixture-ephemeral"}))
        self.assertEqual(socket.sent, [])
        await provider.send_audio(b"\xff")
        socket.reply(delta(b"\xaf"))
        events = provider.events()
        self.assertEqual(await anext(events), Audio(b"\xaf"))
        await events.aclose()

    async def test_elevenlabs_pcm24_converts_both_directions_and_flushes(self):
        socket = FixtureSocket()
        format24 = {"type": "audio/pcm", "rate": 24000}

        async def mint(_key, session):
            self.assertEqual(session["audio"]["input"]["format"], format24)
            self.assertEqual(session["audio"]["output"]["format"], {"type": "audio/pcm"})
            return "fixture-ephemeral"

        socket.reply({"type": "session.created", "session": {"audio": {
            "input": {"format": format24}, "output": {"format": {"type": "audio/pcm"}},
        }}})
        provider = ElevenLabsProvider(connector=socket.connect, secret_minter=mint)
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("elevenlabs", "eleven_realtime_v1_mini", "brian",
                                     options={"elevenlabs_codec": "pcm24"}), ())
        await provider.send_audio(b"\xff" * 800)
        pcm24 = base64.b64decode(socket.sent[-1]["audio"])
        self.assertEqual(len(pcm24) % 2, 0)
        self.assertGreater(len(pcm24), 1600)
        self.assertTrue(all(abs(sample) <= 1 for (sample,) in struct.iter_unpack("<h", pcm24)))
        socket.reply(
            delta(b"\x00\x00" * 2400),
            {"type": "response.done", "response": {"status": "completed", "output": []}},
        )
        events = provider.events()
        rendered = b""
        while isinstance(frame := await anext(events), Audio):
            rendered += frame.pcmu
        self.assertIsInstance(frame, TurnDone)
        self.assertEqual(len(rendered), 800)
        self.assertTrue(set(rendered) <= {0x7F, 0xFF})
        await events.aclose()

    async def test_gemini_pcm_conversion_interruption_and_function_exchange(self):
        socket = FixtureSocket()
        socket.incoming.put_nowait(b'{"setupComplete":{}}')
        provider = GeminiLiveProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        tool = ToolSpec("lab_action", "Local synthetic action.", {"type": "object"})
        await provider.start(profile("gemini", "gemini-4-live", "Kore", instructions="Synthetic lab."), (tool,))
        self.assertEqual(socket.connection[1], {"x-goog-api-key": "fixture-key"})
        self.assertTrue(socket.connection[0].endswith("v1beta.GenerativeService.BidiGenerateContent"))
        setup = socket.sent[-1]["setup"]
        self.assertEqual(setup["model"], "models/gemini-4-live")
        self.assertEqual(setup["generationConfig"]["responseModalities"], ["AUDIO"])
        self.assertEqual(setup["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"], {"type": "object"})
        await provider.send_audio(b"\xff" * 160)
        incoming = socket.sent[-1]["realtimeInput"]["audio"]
        self.assertEqual(incoming["mimeType"], "audio/pcm;rate=8000")
        self.assertEqual(base64.b64decode(incoming["data"]), b"\x00\x00" * 160)
        part = {"inlineData": {"mimeType": "audio/pcm;rate=24000",
                               "data": base64.b64encode(b"\x00\x00" * 2400).decode()}}
        socket.reply(
            {"serverContent": {"modelTurn": {"parts": [part]}}},
            {"serverContent": {"interrupted": True}},
            {"serverContent": {"modelTurn": {"parts": [part]}}},
            {"serverContent": {"turnComplete": True}},
            {"toolCall": {"functionCalls": [{"id": "g_call", "name": "lab_action", "args": {}}]}},
            {"usageMetadata": {"responseTokensDetails": [{"modality": "AUDIO", "tokenCount": 20}]}},
        )
        events = provider.events()
        self.assertIsInstance(await anext(events), Audio)
        self.assertIsInstance(await anext(events), SpeechStarted)
        await provider.interrupt(10)
        self.assertIsInstance(await anext(events), TurnDone)
        self.assertEqual(await anext(events), ToolCall("g_call", "lab_action", {}))
        await provider.tool_result("g_call", "lab_action", {"ok": True})
        self.assertEqual(socket.sent[-1]["toolResponse"]["functionResponses"],
                         [{"id": "g_call", "name": "lab_action", "response": {"ok": True}}])
        self.assertEqual(await anext(events), Usage({"TOTAL_OUTPUT_AUDIO_TOKENS": 20}))
        await events.aclose()

    async def test_grok_vad_codec_and_batch_tool_result(self):
        socket = FixtureSocket()
        socket.reply({"type": "conversation.created"}, {"type": "session.updated", "session": paired_format()})
        provider = GrokVoiceProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        tool = ToolSpec("lab_action", "Local synthetic action.", {"type": "object"})
        await provider.start(profile("grok", "grok-voice-3.0", "eve",
                                     options={"grok_reasoning_effort": "none", "grok_keyterms": "one, two"}), (tool,))
        self.assertEqual(socket.connection[0], "wss://api.x.ai/v1/realtime?model=grok-voice-3.0&reasoning.effort=none")
        session = socket.sent[0]["session"]
        self.assertEqual(session["voice"], "eve")
        self.assertEqual(session["turn_detection"], {"type": "server_vad"})
        self.assertEqual(session["audio"]["input"]["transcription"]["keyterms"], ["one", "two"])
        socket.reply(
            delta(b"\xff" * 160, event_type="response.audio.delta"),
            {"type": "input_audio_buffer.speech_started"},
            {"type": "response.done", "response": {"id": "response_1", "status": "cancelled"}},
            {"type": "response.function_call_arguments.done", "call_id": "call_1", "name": tool.name, "arguments": "{}"},
            {"type": "response.function_call_arguments.done", "call_id": "call_2", "name": tool.name, "arguments": "{}"},
            {"type": "response.done", "response": {"id": "response_2", "status": "completed"}},
        )
        events = provider.events()
        self.assertEqual(await anext(events), Audio(b"\xff" * 160))
        self.assertIsInstance(await anext(events), SpeechStarted)
        await provider.interrupt(30)
        self.assertEqual(socket.sent[-1]["audio_end_ms"], 20)
        self.assertIsInstance(await anext(events), TurnDone)
        self.assertIsInstance(await anext(events), TurnDone)
        first = await anext(events)
        await provider.tool_result(first.call_id, first.name, {})
        self.assertEqual(socket.sent[-1]["item"]["call_id"], "call_1")
        second = await anext(events)
        await provider.tool_result(second.call_id, second.name, {})
        self.assertEqual(socket.sent[-2]["item"]["call_id"], "call_2")
        self.assertEqual(socket.sent[-1]["type"], "response.create")
        self.assertTrue(await provider.farewell("Synthetic call complete."))
        self.assertEqual(socket.sent[-1]["item"]["type"], "force_message")
        await events.aclose()

    async def test_grok_native_web_search_requires_explicit_domain_allowlist(self):
        profiles = (
            ({}, []),
            ({"grok_web_search_domains": ["example.com", "Docs.Example.org"]},
             [{"type": "web_search", "allowed_domains": ["example.com", "docs.example.org"]}]),
        )
        for options, expected in profiles:
            with self.subTest(options=options):
                socket = FixtureSocket()
                socket.reply({"type": "session.updated", "session": paired_format()})
                provider = GrokVoiceProvider(connector=socket.connect)
                self.addAsyncCleanup(provider.close)
                await provider.start(profile("grok", "grok-voice-3.0", "eve", options=options), ())
                self.assertEqual(socket.sent[0]["session"]["tools"], expected)

        for domains in ([], ["https://example.com/search"], ["192.0.2.1"], ["example.com"] * 6):
            with self.subTest(domains=domains):
                socket = FixtureSocket()
                provider = GrokVoiceProvider(connector=socket.connect)
                config = profile("grok", "grok-voice-3.0", "eve", options={"grok_web_search_domains": domains})
                with self.assertRaisesRegex(ProviderError, "^provider_configuration$"):
                    await provider.start(config, ())
                self.assertIsNone(socket.connection)

    def test_exact_provider_selection(self):
        expected = (
            ("openai", "gpt-realtime-2.1", OpenAIRealtimeProvider),
            ("openai", "gpt-live-1.1", GPTLiveProvider),
            ("elevenlabs", "eleven_realtime_v1_mini", ElevenLabsProvider),
            ("gemini", "gemini-4-live", GeminiLiveProvider),
            ("grok", "grok-voice-3.0", GrokVoiceProvider),
        )
        for vendor, model, adapter in expected:
            with self.subTest(vendor=vendor, model=model):
                self.assertIs(type(create_provider(vendor, model)), adapter)
        with self.assertRaises(ProviderError):
            create_provider("openai", "gpt-live-unapproved")
