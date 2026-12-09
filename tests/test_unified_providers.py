import asyncio
import json
import unittest

from websockets.exceptions import ConnectionClosedError

from test_providers import FixtureSocket, profile
from test_providers_additional import FinalizingLiveSocket
from voice_ai_lab.contracts import Audio, Completed, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone, Usage
from voice_ai_lab.providers import create_provider
from voice_ai_lab.providers.gemini import GeminiLiveProvider
from voice_ai_lab.providers.gpt_live import GPTLiveProvider
from voice_ai_lab.providers.phonic import PhonicProvider


class DroppableSocket(FixtureSocket):
    async def recv(self):
        item = await super().recv()
        if isinstance(item, Exception):
            raise item
        return item


def socket_sequence(*sockets):
    sequence = iter(sockets)

    async def connect(url, headers):
        return await next(sequence).connect(url, headers)

    return connect


async def next_event(events):
    async with asyncio.timeout(2):
        return await anext(events)


class UnifiedProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_phonic_config_pcmu_barge_in_local_tools_and_completion(self):
        socket = FixtureSocket()
        socket.reply({"type": "ready_to_start_conversation"}, {"type": "conversation_created", "conversation_id": "fixture-1"})
        provider = PhonicProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        self.assertIs(type(create_provider("phonic", "phonic-1.1")), PhonicProvider)
        tool = ToolSpec("synthetic_lookup", "Look up a lab fixture.", {"type": "object"})
        config = profile("phonic", "phonic-1.1", "grant", language="uk-UA", instructions="Fixture instructions.",
                         turn_detection="native", options={"phonic_agent": "fixture-agent", "phonic_turn_taking": "relaxed"})
        await provider.start(config, (tool,))
        self.assertEqual(socket.connection, ("wss://api.phonic.ai/v1/sts/ws", {"Authorization": "Bearer fixture-key"}))
        session = socket.sent[0]
        self.assertEqual((session["type"], session["agent"], session["voice_id"], session["model"]),
                         ("config", "fixture-agent", "grant", "phonic-1.1"))
        self.assertEqual(session["input_format"], session["output_format"])
        self.assertEqual(session["input_format"], "mulaw_8000")
        self.assertEqual(session["default_language"], "uk")
        self.assertIn("Fixture instructions.", session["system_prompt"])
        self.assertEqual(session["tools"][0]["tool_schema"]["name"], tool.name)
        self.assertEqual(session["mcp_servers"], [])
        await provider.send_audio(b"\xff")
        self.assertEqual(socket.sent[-1], {"type": "audio_chunk", "audio": "/w=="})
        socket.reply(
            {"type": "audio_chunk", "audio": "/w=="}, {"type": "user_started_speaking"},
            {"type": "audio_chunk", "audio": "/g=="}, {"type": "assistant_started_speaking"},
            {"type": "audio_chunk", "audio": "/Q=="}, {"type": "assistant_finished_speaking"},
            {"type": "tool_call", "tool_call_id": "call_a", "tool_name": tool.name, "parameters": {}},
            {"type": "assistant_ended_conversation"},
        )
        events = provider.events()
        self.addAsyncCleanup(events.aclose)
        for expected in (Audio(b"\xff"), SpeechStarted(), Audio(b"\xfd"), TurnDone(), ToolCall("call_a", tool.name, {})):
            self.assertEqual(await next_event(events), expected)
        await provider.tool_result("call_a", tool.name, {"status": "fixture"})
        self.assertEqual(socket.sent[-1], {"type": "tool_call_output", "tool_call_id": "call_a", "output": {"status": "fixture"}})
        self.assertEqual(await next_event(events), Completed())
        await provider.close()
        self.assertTrue(socket.closed)

    async def test_phonic_resumes_once_and_uses_same_conversation(self):
        original, resumed = DroppableSocket(), DroppableSocket()
        original.reply({"type": "conversation_created", "conversation_id": "fixture-1"}, {"type": "ready_to_start_conversation"})
        original.incoming.put_nowait(ConnectionClosedError(None, None))
        resumed.reply({"type": "conversation_reconnected"}, {"type": "audio_chunk", "audio": "/w=="})
        resumed.incoming.put_nowait(ConnectionClosedError(None, None))
        provider = PhonicProvider(connector=socket_sequence(original, resumed))
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("phonic", "phonic-1.1", "grant", turn_detection="native",
                                     options={"phonic_agent": "fixture-agent", "phonic_resume": True}), ())
        events = provider.events()
        self.addAsyncCleanup(events.aclose)
        self.assertEqual(await next_event(events), TurnDone())
        self.assertTrue(original.closed)
        self.assertEqual(resumed.connection[0], "wss://api.phonic.ai/v1/sts/ws?reconnect_conv_id=fixture-1")
        self.assertEqual(resumed.sent, [])
        self.assertEqual(await next_event(events), Audio(b"\xff"))
        with self.assertRaisesRegex(ProviderError, "provider_unavailable"):
            await next_event(events)

    async def test_gemini_resumes_latest_safe_checkpoint_without_replaying(self):
        original, resumed = FixtureSocket(), FixtureSocket()
        original.reply({"setupComplete": {}}, {"sessionResumptionUpdate": {"resumable": True, "newHandle": "old"}},
                       {"sessionResumptionUpdate": {"resumable": True, "newHandle": "fixture-2"}}, {"goAway": {"timeLeft": "2s"}})
        resumed.reply({"setupComplete": {}}, {"serverContent": {"turnComplete": True}}, {"goAway": {"timeLeft": "2s"}})
        provider = GeminiLiveProvider(connector=socket_sequence(original, resumed))
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("gemini", "gemini-4-live", "Kore", options={"gemini_resume": True}), ())
        await provider.send_audio(b"\xff" * 160)
        events = provider.events()
        self.addAsyncCleanup(events.aclose)
        self.assertEqual(await next_event(events), TurnDone())
        self.assertEqual(original.sent[0]["setup"]["sessionResumption"], {})
        self.assertEqual(resumed.sent, [{"setup": {**original.sent[0]["setup"], "sessionResumption": {"handle": "fixture-2"}}}])
        self.assertTrue(original.closed)
        self.assertEqual(await next_event(events), TurnDone())
        with self.assertRaisesRegex(ProviderError, "provider_unavailable"):
            await next_event(events)

    async def test_gemini_does_not_resume_a_non_resumable_checkpoint(self):
        socket = FixtureSocket()
        socket.reply({"setupComplete": {}}, {"sessionResumptionUpdate": {"resumable": True, "newHandle": "old"}},
                     {"sessionResumptionUpdate": {"resumable": False, "newHandle": ""}}, {"goAway": {"timeLeft": "2s"}})
        provider = GeminiLiveProvider(connector=socket_sequence(socket))
        self.addAsyncCleanup(provider.close)
        await provider.start(profile("gemini", "gemini-4-live", "Kore", options={"gemini_resume": True}), ())
        with self.assertRaisesRegex(ProviderError, "provider_unavailable"):
            await next_event(provider.events())

    async def test_gpt_live_managed_functions_send_one_correlated_continuation(self):
        socket = FinalizingLiveSocket()
        socket.reply({"type": "session.started", "session": {"audio": {"format": {"type": "audio/pcmu", "rate": 8000}},
                                                               "delegation": {"type": "responses"}}})
        provider = GPTLiveProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        tool = ToolSpec("synthetic_lookup", "Look up a lab fixture.", {"type": "object"})
        await provider.start(profile("openai", "gpt-live-1.1", "marin", options={"gpt_live_backend_model": "gpt-6-luna"}), (tool,))
        backend = socket.sent[0]["session"]["delegation"]["responses"]
        self.assertEqual(backend["tools"][0]["name"], tool.name)
        self.assertEqual(backend["tool_choice"], "auto")

        def backend_event(kind, **fields):
            return {"type": "response.event", "delegation_id": "del_a", "event": {"type": kind, **fields}}

        socket.reply(
            backend_event("response.created", response={"id": "response_a"}),
            {"type": "session.delegation.created", "delegation": {"target": "responses", "id": "del_a", "response_id": "response_a"}},
            *(backend_event("response.output_item.done", response_id="response_a", item={
                "type": "function_call", "name": tool.name, "arguments": json.dumps({"fixture": case}), "call_id": case,
            }) for case in ("call_1", "call_2")),
            backend_event("response.completed", response={"id": "response_a", "usage": {"input_tokens": 9}}),
            backend_event("response.created", response={"id": "response_b"}),
            backend_event("response.completed", response={"id": "response_b", "usage": {"output_tokens": 3}}),
        )
        events = provider.events()
        self.addAsyncCleanup(events.aclose)
        self.assertEqual(await next_event(events), Usage({"TOTAL_INPUT_TEXT_TOKENS": 9}))
        for case in ("call_1", "call_2"):
            self.assertEqual(await next_event(events), ToolCall(case, tool.name, {"fixture": case}))
            await provider.tool_result(case, tool.name, {"ok": True})
        self.assertEqual([msg["type"] for msg in socket.sent],
                         ["session.start", "response.item.create", "response.item.create", "response.create"])
        self.assertEqual(json.loads(socket.sent[1]["item"]["output"]), {"ok": True})
        self.assertEqual(await next_event(events), Usage({"TOTAL_OUTPUT_TEXT_TOKENS": 3}))
