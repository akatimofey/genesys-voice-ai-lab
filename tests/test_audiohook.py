import asyncio
import base64
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from http import HTTPStatus
from uuid import uuid4

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed, InvalidStatus

from audiohook_fixtures import (
    AUTHORITY, MEDIA, PATH, PROBE_PATH, PROFILE, FixtureClock, control, ingress, open_parameters, signed_headers,
)
from voice_ai_lab.audiohook import AudioHookServer, SessionLimits
from voice_ai_lab.configuration import RuntimeConfig, resolve_session_inputs
from voice_ai_lab.contracts import Audio, Completed, Provider, ProviderError, SpeechStarted, ToolCall, ToolSpec, TurnDone, Usage
from voice_ai_lab.providers.openai_realtime import OpenAIRealtimeProvider
from voice_ai_lab.security import Admission


class FixtureProvider(Provider):
    def __init__(self) -> None:
        self.pending = asyncio.Queue()
        self.audio = asyncio.Queue()
        self.interruptions = asyncio.Queue()
        self.closed = asyncio.Event()
        self.starts = asyncio.Event()

    async def start(self, config, tools):
        self.starts.set()

    async def send_audio(self, pcmu):
        await self.audio.put(pcmu)

    async def tool_result(self, call_id, name, result):
        raise AssertionError("unexpected tool result")

    async def interrupt(self, played_ms):
        await self.interruptions.put(played_ms)

    async def close(self):
        self.closed.set()

    async def events(self):
        while True:
            event = await self.pending.get()
            if isinstance(event, ProviderError):
                raise event
            yield event


@asynccontextmanager
async def local_bridge(factory=FixtureProvider, *, config=None, **options):
    config = config or ingress(probe_paths=(PROBE_PATH,))
    clock = FixtureClock()
    admission = Admission(config, wall_clock=lambda: clock.wall, monotonic_clock=lambda: clock.monotonic)
    clock.tick(6)
    providers = []

    def constructor(vendor, model):
        assert vendor == "openai" and model == "gpt-realtime-2.1"
        provider = factory()
        providers.append(provider)
        return provider

    app = AudioHookServer(config, constructor, admission=admission, **options)
    server = await app.serve("127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield app, port, clock, providers
    finally:
        await app.shutdown()
        assert admission.active_count == 0


def genesys_connection(port, clock, session, path=PATH, *, signed_path=None, headers=None, authority=AUTHORITY):
    return connect(
        f"ws://{authority}{path}", host="127.0.0.1", port=port, proxy=None,
        additional_headers=(
            signed_headers(session, path=signed_path or path, authority=authority, now=clock.wall)
            if headers is None else headers
        ),
        open_timeout=1, close_timeout=0.25,
    )


async def incoming(connection):
    return json.loads(await connection.recv())


async def assert_message(connection, kind, seq, clientseq):
    message = await incoming(connection)
    assert (message["type"], message["seq"], message["clientseq"]) == (kind, seq, clientseq)
    return message["parameters"]


async def open_call(connection, session, **parameters):
    await connection.send(control(session, "open", 1, 0, open_parameters(**parameters)))
    assert (await assert_message(connection, "opened", 1, 1))["media"] == [MEDIA]


async def close_call(connection, session, seq, ack, *, reason="end", position="PT0S"):
    await connection.send(control(session, "close", seq, ack, {"reason": reason}, position=position))
    await assert_message(connection, "closed", ack + 1, seq)


def test_pre_upgrade_signature_route_canonicalization_and_probe():
    async def run():
        async with asyncio.timeout(4), local_bridge() as (app, port, clock, providers):
            trial = str(uuid4())
            for path, authority, headers, status in (
                (PATH, AUTHORITY, {}, HTTPStatus.UNAUTHORIZED),
                (PATH, "rewritten.invalid", signed_headers(trial, now=clock.wall), HTTPStatus.UNAUTHORIZED),
                (PATH + "-extra", AUTHORITY, None, HTTPStatus.NOT_FOUND),
                (PATH + "/", AUTHORITY, None, HTTPStatus.NOT_FOUND),
                (PATH + "?query=1", AUTHORITY, None, HTTPStatus.NOT_FOUND),
            ):
                with pytest.raises(InvalidStatus) as rejected:
                    async with genesys_connection(port, clock, trial, path, authority=authority, headers=headers):
                        pytest.fail("untrusted request was upgraded")
                assert rejected.value.response.status_code == status
            session = str(uuid4())
            loop = asyncio.get_running_loop()
            started = loop.time()
            async with genesys_connection(port, clock, session, PROBE_PATH) as connection:
                assert loop.time() - started < 5
                started = loop.time()
                await connection.send(control(session, "open", 1, 0, open_parameters(probe=True)))
                assert await assert_message(connection, "opened", 1, 1) == {
                    "media": [MEDIA], "startPaused": False, "supportedLanguages": ["en-US"],
                }
                assert loop.time() - started < 5
                await connection.send(bytes([0xFF]) * 160)
                started = loop.time()
                await connection.send(control(session, "ping", 2, 1, {}, position="PT0.02S"))
                assert await assert_message(connection, "pong", 2, 2) == {}
                assert loop.time() - started < 2
                started = loop.time()
                await close_call(connection, session, 3, 2, position="PT0.02S")
                assert loop.time() - started < 5
            assert not providers
            assert app.metrics["provider_started"] == app.metrics["audio_in_bytes"] == 0

    asyncio.run(run())


@pytest.mark.parametrize("with_summary", (False, True))
def test_openai_offline_wire_signed_media_usage_and_escalation(with_summary):
    """Run the actual adapter against a synthetic loopback provider peer."""
    async def run():
        client_audio = b"\x7f" * 160
        provider_audio = b"\xee" * 160
        farewell_audio = b"\xa1" * 160
        validated = asyncio.Event()

        async def openai_peer(socket):
            await socket.send(json.dumps({"type": "session.created"}))
            setup = await incoming(socket)
            session_format = {"type": "audio/pcmu"}
            assert setup["type"] == "session.update"
            for direction in ("input", "output"):
                assert setup["session"]["audio"][direction]["format"] == session_format
            assert {tool["name"] for tool in setup["session"]["tools"]} == {"complete_call", "request_human"}
            await socket.send(json.dumps({
                "type": "session.updated", "session": {"audio": {
                    "input": {"format": session_format}, "output": {"format": session_format},
                }},
            }))
            frame = await incoming(socket)
            assert frame == {
                "type": "input_audio_buffer.append", "audio": base64.b64encode(client_audio).decode("ascii"),
            }
            await socket.send(json.dumps({
                "type": "response.output_audio.delta", "response_id": "fixture-response",
                "item_id": "fixture-item", "content_index": 0,
                "delta": base64.b64encode(provider_audio).decode("ascii"),
            }))
            await socket.send(json.dumps({
                "type": "response.done", "response": {
                    "status": "completed", "usage": {"input_token_details": {"audio_tokens": 10}},
                    "output": [{"type": "function_call", "call_id": "fixture-call",
                                "name": "request_human", "arguments": "{}"}],
                },
            }))
            if with_summary:
                farewell = await incoming(socket)
                assert farewell["type"] == "response.create"
                assert farewell["response"]["tool_choice"] == "none"
                assert "I will connect you to an agent." in farewell["response"]["instructions"]
                await socket.send(json.dumps({
                    "type": "response.output_audio.delta", "response_id": "fixture-farewell",
                    "item_id": "fixture-farewell-item", "content_index": 0,
                    "delta": base64.b64encode(farewell_audio).decode("ascii"),
                }))
                await socket.send(json.dumps({"type": "response.done", "response": {"status": "completed"}}))
                summary = await incoming(socket)
                assert summary["type"] == "response.create"
                assert summary["response"]["conversation"] == summary["response"]["tool_choice"] == "none"
                assert summary["response"]["output_modalities"] == ["text"]
                await socket.send(json.dumps({
                    "type": "response.done", "response": {
                        "status": "completed", "metadata": summary["response"]["metadata"],
                        "usage": {"input_token_details": {"audio_tokens": 40}},
                        "output": [{
                            "type": "message",
                            "content": [{"type": "output_text", "text": "The caller requested a human."}],
                        }],
                    },
                }))
            validated.set()
            await socket.wait_closed()

        async with asyncio.timeout(5), serve(openai_peer, "127.0.0.1", 0, close_timeout=0.2) as upstream:
            upstream_port = upstream.sockets[0].getsockname()[1]

            async def local_connector(url, headers):
                assert url == "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1"
                assert headers.get("Authorization", "").startswith("Bearer ")
                return await connect(f"ws://127.0.0.1:{upstream_port}", proxy=None, close_timeout=0.2)

            def provider():
                return OpenAIRealtimeProvider(connector=local_connector)

            profile = replace(PROFILE, options={
                "escalation_prompt": "I will connect you to an agent.",
                "summary_instructions": "Describe the approved synthetic outcome in one sentence.",
            }) if with_summary else PROFILE
            signup = ingress(profile=profile)
            async with local_bridge(
                provider, config=signup, include_usage=True, enable_call_controls=True, summary_enabled=with_summary,
            ) as (app, port, clock, _):
                session = str(uuid4())
                async with genesys_connection(port, clock, session) as connection:
                    await open_call(connection, session)
                    await connection.send(client_audio)
                    assert await connection.recv() == provider_audio
                    if with_summary:
                        assert await connection.recv() == farewell_audio
                    disconnect = await assert_message(connection, "disconnect", 2, 1)
                    expected = {
                        "ESCALATION_REQUIRED": "true", "ESCALATION_REASON": "caller_requested_agent",
                        "CONVERSATION_DURATION": "0.02", "TOTAL_INPUT_AUDIO_TOKENS": "10",
                    }
                    if with_summary:
                        expected["COMPLETION_SUMMARY"] = "Escalation requested."
                        expected["CONVERSATION_SUMMARY"] = "The caller requested a human."
                    assert disconnect == {"reason": "completed", "outputVariables": expected}
                    await close_call(connection, session, 2, 2, reason="disconnect", position="PT0.02S")
                assert validated.is_set()
                assert app.metrics["audio_in_bytes"] == 160
                assert app.metrics["audio_out_bytes"] == (320 if with_summary else 160)
                assert app.metrics["summary_total_input_audio_tokens"] == (40 if with_summary else 0)

    asyncio.run(run())


@pytest.mark.parametrize("change, reason, info", (
    ({"organizationId": str(uuid4())}, "unauthorized", "organization_mismatch"),
    ({"conversationId": "bad-id"}, "error", "invalid_open"),
    ({"inputVariables": {"AI_VENDOR": "different"}}, "error", "invalid_input_variables"),
    ({"inputVariables": {"AI_VENDOR": "openai", "PROMPT": "fixture override"}}, "error", "invalid_input_variables"),
    ({"media": [{**MEDIA, "rate": 16000}]}, "error", "unsupported_media"),
    ({"media": [{**MEDIA, "channels": ["external", "internal"]}]}, "error", "unsupported_media"),
))
def test_invalid_open_never_allocates_provider(change, reason, info):
    async def run():
        async with asyncio.timeout(3), local_bridge() as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                await connection.send(control(session, "open", 1, 0, open_parameters(**change)))
                assert await assert_message(connection, "disconnect", 1, 1) == {"reason": reason, "info": info}
                await close_call(connection, session, 2, 1, reason="error")
            assert not providers

    asyncio.run(run())


def test_mismatched_open_session_and_out_of_sequence_retain_last_valid_ack():
    async def run():
        async with asyncio.timeout(4), local_bridge() as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                await connection.send(control(str(uuid4()), "open", 1, 0, open_parameters()))
                assert await assert_message(connection, "disconnect", 1, 0) == {
                    "reason": "unauthorized", "info": "session_mismatch",
                }
                await close_call(connection, session, 1, 1, reason="error")
            assert not providers
            another = str(uuid4())
            async with genesys_connection(port, clock, another) as connection:
                await open_call(connection, another)
                await connection.send(control(another, "ping", 4, 1, {}))
                assert await assert_message(connection, "disconnect", 2, 1) == {
                    "reason": "error", "info": "invalid_sequence",
                }
                await close_call(connection, another, 2, 2, reason="error")
            assert providers[0].closed.is_set()

    asyncio.run(run())


def test_capacity_isolation_replay_and_health():
    async def run():
        config = ingress(max_live_sessions=2)
        async with asyncio.timeout(4), local_bridge(config=config) as (app, port, clock, providers):
            async with httpx.AsyncClient(trust_env=False) as http:
                for path in ("/healthz", "/readyz"):
                    response = await http.get(f"http://127.0.0.1:{port}{path}")
                    assert response.status_code == 200 and response.text == "ok\n"
                response = await http.get(f"http://127.0.0.1:{port}/healthz", headers={"Host": AUTHORITY})
                assert response.status_code == 404

            first, second, excess = (str(uuid4()) for _ in range(3))
            reused = signed_headers(first, now=clock.wall)
            async with genesys_connection(port, clock, first, headers=reused) as one:
                await open_call(one, first)
                async with genesys_connection(port, clock, second) as two:
                    await open_call(two, second)
                    for session, status in ((first, 401), (excess, 503)):
                        with pytest.raises(InvalidStatus) as rejected:
                            async with genesys_connection(port, clock, session):
                                pytest.fail("admission limit failed")
                        assert rejected.value.response.status_code == status
                    assert app.admission.active_count == 2
                    await asyncio.gather(one.send(b"\xda" * 160), two.send(b"\xfb" * 160))
                    assert await providers[0].audio.get() == b"\xda" * 160
                    assert await providers[1].audio.get() == b"\xfb" * 160
                    await asyncio.gather(providers[0].pending.put(Completed(False)), close_call(two, second, 2, 1))
                    await providers[1].closed.wait()
                    assert not providers[0].closed.is_set()
                    assert (await assert_message(one, "disconnect", 2, 1))["outputVariables"]["ESCALATION_REQUIRED"] == "false"
                    await close_call(one, first, 2, 2, reason="disconnect")
                await providers[0].closed.wait()
            with pytest.raises(InvalidStatus) as rejected:
                async with genesys_connection(port, clock, first, headers=reused):
                    pytest.fail("replay reservation was lost")
            assert rejected.value.response.status_code == 401

    asyncio.run(run())


def test_invalid_transport_upgrade_releases_signed_capacity():
    async def run():
        async with asyncio.timeout(4), local_bridge(config=ingress(max_live_sessions=1)) as (app, port, clock, providers):
            session = str(uuid4())
            valid_headers = dict(signed_headers(session, now=clock.wall).raw_items())
            async with httpx.AsyncClient(trust_env=False) as http:
                response = await http.get(
                    f"http://127.0.0.1:{port}{PATH}", headers={**valid_headers, "Host": AUTHORITY},
                )
                assert response.status_code == 426
            assert app.admission.active_count == 0
            assert not providers
            async with genesys_connection(port, clock, str(uuid4())):
                assert app.admission.active_count == 1

    asyncio.run(run())


@pytest.mark.parametrize("event", ("early_audio", "duplicate_open", "bad_version", "frame_oversize"))
def test_malformed_state_message_and_wire_size_are_bounded(event):
    async def run():
        limits = SessionLimits(max_message_bytes=1024, max_control_bytes=700)
        async with asyncio.timeout(3), local_bridge(limits=limits) as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                if event == "frame_oversize":
                    await connection.send(bytes(1025))
                    with pytest.raises(ConnectionClosed) as closed:
                        await connection.recv()
                    assert closed.value.rcvd.code == 1009
                    assert not providers
                elif event == "duplicate_open":
                    await open_call(connection, session)
                    await connection.send(control(session, "open", 2, 1, open_parameters()))
                    assert (await assert_message(connection, "disconnect", 2, 2))["info"] == "unexpected_message"
                    await close_call(connection, session, 3, 2, reason="error")
                    assert providers[0].closed.is_set()
                else:
                    data = bytes(160) if event == "early_audio" else control(
                        session, "open", 1, 0, open_parameters(), version="3",
                    )
                    await connection.send(data)
                    expected = "invalid_control" if event == "early_audio" else "unsupported_version"
                    assert await assert_message(connection, "disconnect", 1, 0) == {"reason": "error", "info": expected}
                    await close_call(connection, session, 1, 1, reason="error")
                    assert not providers

    asyncio.run(run())


def test_provider_start_deadline_and_client_can_close_before_opened():
    class SlowStart(FixtureProvider):
        async def start(self, config, tools):
            self.starts.set()
            await asyncio.Future()

    async def run():
        limits = SessionLimits(provider_start_seconds=0.15)
        async with asyncio.timeout(3), local_bridge(SlowStart, limits=limits) as (_app, port, clock, providers):
            first = str(uuid4())
            async with genesys_connection(port, clock, first) as connection:
                await connection.send(control(first, "open", 1, 0, open_parameters()))
                assert await assert_message(connection, "disconnect", 1, 1) == {
                    "reason": "error", "info": "provider_start_failed",
                }
                await close_call(connection, first, 2, 1, reason="error")
            second = str(uuid4())
            async with genesys_connection(port, clock, second) as connection:
                await connection.send(control(second, "open", 1, 0, open_parameters()))
                while len(providers) < 2:
                    await asyncio.sleep(0)
                await providers[1].starts.wait()
                await close_call(connection, second, 2, 0)
            third = str(uuid4())
            async with genesys_connection(port, clock, third) as connection:
                await close_call(connection, third, 1, 0)
            assert len(providers) == 2 and all(provider.closed.is_set() for provider in providers)

    asyncio.run(run())


def test_queue_bounds_and_provider_failure_omit_sensitive_log_content(caplog):
    class SlowInput(FixtureProvider):
        async def send_audio(self, pcmu):
            await self.audio.put(pcmu)
            await asyncio.Future()

    async def run():
        limits = SessionLimits(input_queue_frames=1, operation_seconds=0.2)
        async with asyncio.timeout(4), local_bridge(SlowInput, limits=limits) as (_app, port, clock, providers):
            first = str(uuid4())
            async with genesys_connection(port, clock, first) as connection:
                await open_call(connection, first)
                await connection.send(b"SYNTHETIC_MEDIA_SENTINEL")
                await providers[0].audio.get()
                await connection.send(b"\xff" * 160)
                await connection.send(b"\xff" * 160)
                assert await assert_message(connection, "disconnect", 2, 1) == {
                    "reason": "error", "info": "input_overflow",
                }
                await close_call(connection, first, 2, 2, reason="error")
            second = str(uuid4())
            async with genesys_connection(port, clock, second) as connection:
                await open_call(connection, second)
                await providers[1].pending.put(ProviderError("SYNTHETIC_PROVIDER_FAILURE_DETAIL"))
                assert await assert_message(connection, "disconnect", 2, 1) == {
                    "reason": "error", "info": "call_unavailable",
                }
                await close_call(connection, second, 2, 2, reason="error")
            assert all(provider.closed.is_set() for provider in providers)

    with caplog.at_level("DEBUG"):
        asyncio.run(run())
    logs = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("voice_ai_lab"))
    assert "session_finished" in logs
    for sentinel in ("SYNTHETIC_", "call_unavailable\nSYNTHETIC", "local-disposable-test-key", "signature-input"):
        assert sentinel not in logs


def test_unified_signed_calls_isolate_provider_tools_credentials_and_outputs(caplog):
    class Registry:
        specs = (ToolSpec("fixture_lookup", "Look up synthetic data.", {"type": "object"}),)

        async def invoke(self, name, args):
            assert name == "fixture_lookup" and args == {"kind": "fixture"}
            return {"result": "fixture"}

    class CallProvider(FixtureProvider):
        async def start(self, config, tools):
            self.config, self.tools = config, {tool.name for tool in tools}

        async def tool_result(self, call_id, name, result):
            assert (call_id, name, result) == ("lookup_1", "fixture_lookup", {"result": "fixture"})

    async def run():
        first = replace(PROFILE, api_key="fixture-openai-secret", instructions="FIXTURE_PRIVATE_PROMPT",
                        options={"profile_name": "openai", "tools": ("fixture_lookup",)})
        second = replace(PROFILE, vendor="elevenlabs", model="eleven_realtime_v1_mini", voice="brian",
                         api_key="fixture-elevenlabs-secret", options={"profile_name": "elevenlabs", "tools": ()})
        ingress_config = ingress(profile=first)
        settings = RuntimeConfig("multi_provider", AUTHORITY, ingress_config.organization_id, "", b"",
                                 {PATH: first}, (), True, True, True, 60, {},
                                 {"openai": first, "elevenlabs": second}, frozenset({"phonic"}), "openai")
        clock = FixtureClock()
        admission = Admission(ingress_config, wall_clock=lambda: clock.wall, monotonic_clock=lambda: clock.monotonic)
        clock.tick(6)
        providers = {}

        def constructor(vendor, model):
            peer = CallProvider()
            providers[vendor] = peer
            return peer

        app = AudioHookServer(ingress_config, constructor, admission=admission, tools=Registry(),
                              input_resolver=partial(resolve_session_inputs, settings), enable_call_controls=True,
                              summary_enabled=True, include_usage=True, debug=True)
        server = await app.serve("127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        first_id, second_id, missing_id = (str(uuid4()) for _ in range(3))
        try:
            async with asyncio.timeout(4), genesys_connection(port, clock, first_id) as a, genesys_connection(port, clock, second_id) as b:
                await asyncio.gather(open_call(a, first_id, inputVariables={"AI_PROFILE": "openai"}),
                                     open_call(b, second_id, inputVariables={"AI_VENDOR": "elevenlabs"}))
                one, two = providers["openai"], providers["elevenlabs"]
                assert one is not two and one.config.api_key != two.config.api_key
                assert one.tools - two.tools == {"fixture_lookup"}
                await one.pending.put(ToolCall("lookup_1", "fixture_lookup", {"kind": "fixture"}))
                await one.pending.put(Usage({"TOTAL_OUTPUT_AUDIO_TOKENS": 12}))
                await one.pending.put(ToolCall("finish_1", "complete_call", {"summary": "The synthetic request was resolved."}))
                await two.pending.put(ToolCall("handoff_1", "request_human", {}))
                one_output = (await assert_message(a, "disconnect", 2, 1))["outputVariables"]
                two_output = (await assert_message(b, "disconnect", 2, 1))["outputVariables"]
                assert one_output["CONVERSATION_SUMMARY"] == "The synthetic request was resolved."
                assert one_output["TOTAL_OUTPUT_AUDIO_TOKENS"] == "12"
                assert two_output["ESCALATION_REQUIRED"] == "true"
                assert "CONVERSATION_SUMMARY" not in two_output and "TOTAL_OUTPUT_AUDIO_TOKENS" not in two_output
                await close_call(a, first_id, 2, 2)
                await close_call(b, second_id, 2, 2)
            async with genesys_connection(port, clock, missing_id) as connection:
                await connection.send(control(missing_id, "open", 1, 0, open_parameters(inputVariables={"AI_PROFILE": "phonic"})))
                assert (await assert_message(connection, "disconnect", 1, 1))["info"] == "call_profile_unavailable"
                await close_call(connection, missing_id, 2, 1, reason="error")
        finally:
            await app.shutdown()
        assert admission.active_count == 0 and all(provider.closed.is_set() for provider in providers.values())
        assert set(providers) == {"openai", "elevenlabs"}

    with caplog.at_level("INFO"):
        asyncio.run(run())
    records = [json.loads(record.getMessage()) for record in caplog.records if record.name == "voice_ai_lab.audiohook"]
    assert any(item["model"] == "eleven_realtime_v1_mini" and item["provider_cleanup"] == "closed" for item in records)
    assert any(item["tools"][0]["name"] == "fixture_lookup" for item in records if item["tools"])
    assert "fixture-openai-secret" not in caplog.text and "FIXTURE_PRIVATE_PROMPT" not in caplog.text


def test_barge_in_discards_pending_output_and_keeps_bidirectional_controls_live():
    async def run():
        async with asyncio.timeout(4), local_bridge() as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                await open_call(connection, session)
                peer = providers[0]
                await peer.pending.put(Audio(bytes([0xDA]) * 1600))
                assert await connection.recv() == bytes([0xDA]) * 160
                await connection.send(control(session, "playback_started", 2, 1, {}))
                await peer.pending.put(SpeechStarted())
                seen = await connection.recv()
                while isinstance(seen, bytes):
                    seen = await connection.recv()
                barge_in = json.loads(seen)
                assert barge_in["type"] == "event"
                assert barge_in["parameters"] == {"entities": [{"type": "barge_in", "data": {}}]}
                assert 20 <= await peer.interruptions.get() < 200
                await connection.send(control(session, "playback_completed", 3, 2, {}))
                await connection.send(control(session, "ping", 4, 2, {}))
                assert await assert_message(connection, "pong", 3, 4) == {}
                await peer.pending.put(Audio(bytes([0xFB]) * 160))
                await peer.pending.put(TurnDone())
                assert await connection.recv() == bytes([0xFB]) * 160
                await close_call(connection, session, 5, 3)

    asyncio.run(run())


@pytest.mark.parametrize("deadline", ("client_idle", "session_deadline"))
def test_call_deadlines_release_idle_and_active_slots(deadline):
    async def run():
        limits = SessionLimits(
            idle_seconds=0.15 if deadline == "client_idle" else 2.0,
            max_session_seconds=2.0 if deadline == "client_idle" else 0.15,
        )
        async with asyncio.timeout(3), local_bridge(limits=limits) as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                await open_call(connection, session)
                assert await assert_message(connection, "disconnect", 2, 1) == {
                    "reason": "error", "info": deadline,
                }
                await close_call(connection, session, 2, 2, reason="error")
            assert providers[0].closed.is_set()

    asyncio.run(run())


def test_local_forwarder_preserves_signed_authority_and_target():
    async def run():
        async with asyncio.timeout(4), local_bridge() as (_app, port, clock, providers):
            forwarding_done = asyncio.Event()

            async def forward(incoming_reader, incoming_writer):
                origin_reader, origin_writer = await asyncio.open_connection("127.0.0.1", port)

                async def copy(source, destination):
                    while block := await source.read(2048):
                        destination.write(block)
                        await destination.drain()

                directions = (
                    asyncio.create_task(copy(incoming_reader, origin_writer)),
                    asyncio.create_task(copy(origin_reader, incoming_writer)),
                )
                try:
                    await asyncio.wait(directions, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for direction in directions:
                        direction.cancel()
                    await asyncio.gather(*directions, return_exceptions=True)
                    for writer in (incoming_writer, origin_writer):
                        writer.close()
                        await writer.wait_closed()
                    forwarding_done.set()

            async with await asyncio.start_server(forward, "127.0.0.1", 0) as proxy:
                proxy_port = proxy.sockets[0].getsockname()[1]
                session = str(uuid4())
                async with genesys_connection(proxy_port, clock, session, PROBE_PATH) as connection:
                    await open_call(connection, session, probe=True)
                    await close_call(connection, session, 2, 1)
                await forwarding_done.wait()
                assert not providers

    asyncio.run(run())


def test_client_pause_and_resume_set_media_boundary():
    async def run():
        async with asyncio.timeout(4), local_bridge() as (_app, port, clock, providers):
            session = str(uuid4())
            async with genesys_connection(port, clock, session) as connection:
                await open_call(connection, session)
                await connection.send(control(session, "paused", 2, 1, {}))
                await connection.send(control(session, "ping", 3, 1, {}, position="PT0.04S"))
                assert await assert_message(connection, "pong", 2, 3) == {}
                await connection.send(control(session, "resumed", 4, 2, {
                    "start": "PT0S", "discarded": "PT0.04S",
                }, position="PT0.04S"))
                await connection.send(b"\xff" * 160)
                assert await providers[0].audio.get() == b"\xff" * 160
                await connection.send(control(session, "paused", 5, 2, {}, position="PT0.06S"))
                await connection.send(b"\xee" * 160)
                assert await assert_message(connection, "disconnect", 3, 5) == {
                    "reason": "error", "info": "invalid_audio",
                }
                assert providers[0].audio.empty()
                await close_call(connection, session, 6, 3, reason="error", position="PT0.06S")

    asyncio.run(run())
