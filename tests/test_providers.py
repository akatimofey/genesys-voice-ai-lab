import asyncio
import base64
import json
import unittest

from voice_ai_lab.contracts import Audio, ProviderConfig, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone, Usage
from voice_ai_lab.providers.openai_realtime import OpenAIRealtimeProvider


class FixtureSocket:
    def __init__(self) -> None:
        self.sent = []
        self.incoming = asyncio.Queue()
        self.connection = None
        self.closed = False

    def reply(self, *messages) -> None:
        for event in messages:
            self.incoming.put_nowait(json.dumps(event))

    async def connect(self, url, headers):
        self.connection = url, dict(headers)
        return self

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        return await self.incoming.get()

    async def close(self):
        self.closed = True


def profile(vendor="openai", model="gpt-realtime-2.1", voice="marin", **options):
    return ProviderConfig(vendor=vendor, model=model, voice=voice, api_key="fixture-key", **options)


def paired_format(codec="audio/pcmu"):
    return {"audio": {"input": {"format": {"type": codec}}, "output": {"format": {"type": codec}}}}


def delta(pcmu, response_id="response_1", item_id="audio_1", event_type="response.output_audio.delta"):
    return {
        "type": event_type,
        "response_id": response_id,
        "item_id": item_id,
        "content_index": 0,
        "delta": base64.b64encode(pcmu).decode(),
    }


class OpenAIRealtimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.socket = FixtureSocket()
        self.provider = OpenAIRealtimeProvider(connector=self.socket.connect)
        self.addAsyncCleanup(self.provider.close)
        self.events = self.provider.events()
        self.addAsyncCleanup(self.close_events)

    async def close_events(self):
        await self.events.aclose()

    def accepted_session(self, codec="audio/pcmu"):
        self.socket.reply(
            {"type": "session.created"},
            {"type": "session.updated", "session": paired_format(codec)},
        )

    async def test_native_pcmu_setup_usage_and_barge_in(self):
        self.accepted_session()
        await self.provider.start(
            profile(max_output_tokens=200, language="fr-FR", instructions="Synthetic lab.",
                    options={"agent_name": "Lab Assistant", "company_name": "Example Lab"}),
            (),
        )
        url, headers = self.socket.connection
        self.assertEqual(url, "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1")
        self.assertEqual(headers, {"Authorization": "Bearer fixture-key"})
        update = self.socket.sent[0]["session"]
        self.assertEqual(update["audio"]["input"]["format"], {"type": "audio/pcmu"})
        self.assertEqual(update["audio"]["output"], {"format": {"type": "audio/pcmu"}, "voice": "marin"})
        self.assertTrue(update["audio"]["input"]["turn_detection"]["interrupt_response"])
        self.assertEqual(update["max_output_tokens"], 200)
        self.assertEqual(update["tools"], [])
        self.assertEqual(update["tool_choice"], "none")
        self.assertEqual(
            update["instructions"],
            "Synthetic lab.\nUse fr-FR for spoken replies.\nYour assistant name is Lab Assistant.\n"
            "Your company name is Example Lab.",
        )

        await self.provider.send_audio(b"\xff\xaf")
        self.assertEqual(self.socket.sent[-1], {"type": "input_audio_buffer.append", "audio": "/68="})
        self.socket.reply(
            delta(b"\xfe" * 160),
            {"type": "input_audio_buffer.speech_started"},
            delta(b"\xfd" * 160),
            {
                "type": "response.done",
                "response": {
                    "status": "cancelled",
                    "usage": {
                        "input_token_details": {"audio_tokens": 7, "cached_tokens_details": {"audio_tokens": 3}},
                        "output_token_details": {"audio_tokens": 4},
                    },
                },
            },
            delta(b"\xfc", "response_2", "audio_2"),
        )
        self.assertEqual(await anext(self.events), Audio(b"\xfe" * 160))
        self.assertIsInstance(await anext(self.events), SpeechStarted)
        await self.provider.interrupt(12)
        self.assertEqual(
            self.socket.sent[-1],
            {"type": "conversation.item.truncate", "item_id": "audio_1", "content_index": 0, "audio_end_ms": 12},
        )
        self.assertEqual(
            await anext(self.events),
            Usage({"TOTAL_INPUT_AUDIO_TOKENS": 7, "TOTAL_INPUT_CACHED_AUDIO_TOKENS": 3,
                   "TOTAL_OUTPUT_AUDIO_TOKENS": 4}),
        )
        self.assertIsInstance(await anext(self.events), TurnDone)
        self.assertEqual(await anext(self.events), Audio(b"\xfc"))

    async def test_only_completed_allowlisted_tools_and_bounded_result(self):
        self.accepted_session()
        tool = ToolSpec("synthetic_tool", "Exercise the offline contract.", {"type": "object"})
        await self.provider.start(profile(), (tool,))
        self.assertEqual(self.socket.sent[0]["session"]["tools"][0]["name"], tool.name)
        item = {"type": "function_call", "name": tool.name, "call_id": "call_1", "arguments": "{}"}
        self.socket.reply(
            {"type": "response.done", "response": {"status": "cancelled", "output": [item]}},
            {"type": "response.done", "response": {"status": "completed", "output": [item]}},
        )
        self.assertIsInstance(await anext(self.events), TurnDone)
        self.assertIsInstance(await anext(self.events), TurnDone)
        self.assertEqual(await anext(self.events), ToolCall("call_1", "synthetic_tool", {}))
        with self.assertRaises(ProviderError):
            await self.provider.tool_result("call_1", "other_tool", {})
        await self.provider.tool_result("call_1", "synthetic_tool", {"ok": True})
        self.assertEqual(
            self.socket.sent[-2:],
            [{"type": "conversation.item.create",
              "item": {"type": "function_call_output", "call_id": "call_1", "output": '{"ok":true}'}},
             {"type": "response.create"}],
        )
        with self.assertRaises(ProviderError):
            await self.provider.tool_result("call_1", "synthetic_tool", {})

    async def test_codec_mismatch_and_setup_error_are_sanitized(self):
        self.accepted_session("audio/pcm")
        with self.assertRaises(ProviderError) as error:
            await self.provider.start(profile(), ())
        self.assertEqual(error.exception.code, "provider_protocol")
        self.assertTrue(self.socket.closed)

        socket = FixtureSocket()
        socket.reply({"type": "session.created"}, {"type": "error", "error": {"message": "fixture secret"}})
        provider = OpenAIRealtimeProvider(connector=socket.connect)
        with self.assertRaises(ProviderError) as error:
            await provider.start(profile(), ())
        self.assertEqual(error.exception.code, "provider_rejected")
        self.assertNotIn("fixture secret", str(error.exception))
        self.assertTrue(socket.closed)

    async def test_setup_deadline_closes_socket(self):
        provider = OpenAIRealtimeProvider(connector=self.socket.connect, startup_timeout=0.01)
        with self.assertRaises(ProviderError) as error:
            await provider.start(profile(), ())
        self.assertEqual(error.exception.code, "provider_timeout")
        self.assertTrue(self.socket.closed)

    async def test_out_of_band_summary_is_opt_in_and_correlated(self):
        class SummarySocket(FixtureSocket):
            async def send(self, message):
                await super().send(message)
                response = self.sent[-1].get("response", {})
                if response.get("conversation") == "none":
                    reply = {
                        "status": "completed",
                        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Lab task completed."}]}],
                        "usage": {"output_token_details": {"text_tokens": 4}},
                    }
                    self.reply({"type": "response.done", "response": dict(reply, metadata={"other": "event"})})
                    self.reply({"type": "response.done", "response": dict(reply, metadata=response["metadata"])})

        socket = SummarySocket()
        socket.reply({"type": "session.created"}, {"type": "session.updated", "session": paired_format()})
        provider = OpenAIRealtimeProvider(connector=socket.connect)
        self.addAsyncCleanup(provider.close)
        self.assertIsNone(await provider.summarize())
        await provider.start(profile(options={"summary_instructions": "Describe the lab result."}), ())
        summary = await provider.summarize()
        self.assertEqual(summary.text, "Lab task completed.")
        self.assertEqual(summary.usage, {"TOTAL_OUTPUT_TEXT_TOKENS": 4})
        self.assertEqual(socket.sent[-1]["response"]["output_modalities"], ["text"])
        self.assertEqual(socket.sent[-1]["response"]["tool_choice"], "none")
        self.assertIsNone(await provider.summarize())
