"""Bounded Genesys Audio Connector v2 ingress and call lifecycle."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from collections import Counter
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from decimal import Decimal
from http import HTTPStatus
from ipaddress import ip_address
from typing import Protocol

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from .audio import PCMU_RATE, PlaybackBuffer
from .configuration import ProfileSelectionError
from .contracts import (
    USAGE_FIELDS, Audio, Completed, Provider, ProviderConfig, ProviderError,
    ProviderEvent, SpeechStarted, Summary, ToolCall, ToolSpec, TurnDone, Usage,
)
from .security import (
    Admission, AdmissionUnavailable, AuthenticationError, IngressConfig,
    SignedRequest, parse_uuid, single_header,
)

_LOG = logging.getLogger(__name__)
_TRANSPORT_LOG = logging.Logger("voice_ai_lab.transport.audiohook", logging.CRITICAL + 1)
_TRANSPORT_LOG.addHandler(logging.NullHandler())
_MEDIA = {"type": "audio", "format": "PCMU", "channels": ["external"], "rate": 8000}
_DURATION = re.compile(r"PT([0-9]{1,10}(?:\.[0-9]{1,12})?)S")
_LANGUAGE = re.compile(r"[a-z]{2,3}(?:-(?:[a-zA-Z]{2,3}|[0-9]{3}))?")
_CALL_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_HEALTH_AUTHORITY = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?")
_CLOSE_REASONS = {"end", "disconnect", "error"}
_EMPTY_INPUT = {"type": "object", "properties": {}, "additionalProperties": False}
_SUMMARY_INPUT = {**_EMPTY_INPUT, "properties": {"summary": {
    "type": "string", "description": "Optional short summary of the synthetic request and outcome. Leave out names and identifiers.",
}}}
_CALL_CONTROLS = {
    "complete_call": "Finish the lab call once the caller confirms their request is resolved.",
    "request_human": "Finish the lab call and request a human handoff if the caller asks.",
}


class ToolRegistry(Protocol):
    @property
    def specs(self) -> tuple[ToolSpec, ...]: ...

    async def invoke(self, name: str, args: dict) -> dict: ...


@dataclass(frozen=True, slots=True)
class SessionLimits:
    open_seconds: float = 4.5
    provider_start_seconds: float = 3.0
    operation_seconds: float = 1.5
    idle_seconds: float = 30.0
    max_session_seconds: float = 180.0
    close_seconds: float = 3.0
    playback_seconds: float = 2.0
    summary_seconds: float = 3.0
    input_queue_frames: int = 32
    playback_bytes: int = 16_000
    max_message_bytes: int = 64_000
    max_control_bytes: int = 8_192
    max_tool_calls: int = 8
    tool_seconds: float = 5.0

    def __post_init__(self) -> None:
        timings = (
            (self.open_seconds, 4.9), (self.provider_start_seconds, 4.5),
            (self.operation_seconds, 1.8), (self.idle_seconds, 180.0),
            (self.max_session_seconds, 900.0), (self.close_seconds, 4.9),
            (self.playback_seconds, 5.0), (self.summary_seconds, 5.0), (self.tool_seconds, 5.0),
        )
        if any(type(value) not in (int, float) or not 0 < value <= maximum for value, maximum in timings):
            raise ValueError("invalid session deadline")
        if self.provider_start_seconds >= self.open_seconds:
            raise ValueError("provider startup exceeds open deadline")
        ceilings = (
            (self.input_queue_frames, 1, 128), (self.playback_bytes, 160, 64_000),
            (self.max_message_bytes, 240, 64_000), (self.max_control_bytes, 240, self.max_message_bytes),
            (self.max_tool_calls, 1, 32),
        )
        if any(type(value) is not int or not minimum <= value <= maximum for value, minimum, maximum in ceilings):
            raise ValueError("invalid session size limit")
        if self.playback_bytes % 160:
            raise ValueError("playback alignment")


class _SessionFailure(Exception):
    def __init__(self, code: str, reason: str = "error") -> None:
        self.code = code
        self.reason = reason
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class _Terminal:
    code: str
    completed: bool | None = None
    summary: str | None = None


@dataclass(slots=True)
class _Pending:
    signed: SignedRequest
    profile: ProviderConfig
    probe_only: bool
    claimed: bool = False


def _unique_pairs(pairs: list[tuple]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("invalid JSON constant")


def _duration(value: object) -> Decimal:
    match = _DURATION.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise _SessionFailure("invalid_position")
    return Decimal(match[1])


def _locale(value: object) -> bool:
    return isinstance(value, str) and _LANGUAGE.fullmatch(value) is not None


def _default_inputs(config: ProviderConfig, inputs: dict[str, str]) -> ProviderConfig:
    approved = {
        "AI_VENDOR": config.vendor, "LANGUAGE": config.language, "AI_MODEL": config.model,
        "AI_VOICE": config.voice,
    }
    if config.max_output_tokens is not None:
        approved["AI_MAX_OUTPUT_TOKENS"] = str(config.max_output_tokens)
    if inputs.get("AI_VENDOR") != config.vendor or any(
        key not in approved or value != approved[key] for key, value in inputs.items()
    ):
        raise ValueError("invalid inputs")
    return config


class AudioHookServer:
    def __init__(
        self,
        ingress: IngressConfig,
        provider_factory: Callable[[str, str], Provider],
        *,
        tools: ToolRegistry | None = None,
        limits: SessionLimits = SessionLimits(),
        input_resolver: Callable[[ProviderConfig, dict[str, str]], ProviderConfig] = _default_inputs,
        admission: Admission | None = None,
        enable_call_controls: bool = False,
        summary_enabled: bool = False,
        include_usage: bool = False,
        farewell_text: str = "",
        debug: bool = False,
    ) -> None:
        self.ingress = ingress
        self.admission = admission or Admission(ingress)
        if self.admission.config is not ingress:
            raise ValueError("invalid admission configuration")
        self.limits = limits
        self.provider_factory = provider_factory
        self.input_resolver = input_resolver
        self.tools = tools
        self.enable_call_controls = enable_call_controls
        self.summary_enabled = summary_enabled
        self.include_usage = include_usage
        self.debug = debug
        if not isinstance(farewell_text, str) or len(farewell_text) > 256:
            raise ValueError("invalid farewell configuration")
        self.farewell_text = farewell_text
        self.metrics: Counter = Counter()
        self._pending: dict[ServerConnection, _Pending] = {}
        self._watchers: set[asyncio.Task] = set()
        self._server: Server | None = None

    @staticmethod
    def _health_request(connection: ServerConnection, request: Request) -> bool:
        remote = connection.remote_address
        if not isinstance(remote, tuple) or not ip_address(remote[0]).is_loopback:
            return False
        try:
            host = single_header(request.headers, "host")
        except AuthenticationError:
            return False
        return _HEALTH_AUTHORITY.fullmatch(host) is not None

    def _process_request(self, connection: ServerConnection, request: Request) -> Response | None:
        path = request.path
        if path in ("/healthz", "/readyz") and self._health_request(connection, request):
            if path == "/readyz" and not self.admission.ready:
                return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable\n")
            return connection.respond(HTTPStatus.OK, "ok\n")

        profile = self.ingress.route_profiles.get(path)
        probe_only = path in self.ingress.probe_paths
        if profile is None and not probe_only:
            self.metrics["route_rejected"] += 1
            return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        if profile is None:
            profile = next(iter(self.ingress.route_profiles.values()))
        try:
            signed = self.admission.acquire(path, request.headers)
        except AuthenticationError:
            self.metrics["authentication_rejected"] += 1
            return connection.respond(HTTPStatus.UNAUTHORIZED, "unauthorized\n")
        except AdmissionUnavailable:
            self.metrics["admission_unavailable"] += 1
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "unavailable\n")
        self._pending[connection] = _Pending(signed, profile, probe_only)
        watcher = asyncio.create_task(self._watch_upgrade(connection))
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watchers.discard)
        return None

    async def _watch_upgrade(self, connection: ServerConnection) -> None:
        await connection.wait_closed()
        pending = self._pending.get(connection)
        if pending is not None and not pending.claimed:
            self._release(connection)

    def _process_response(
        self, connection: ServerConnection, _request: Request, response: Response,
    ) -> Response:
        if response.status_code != HTTPStatus.SWITCHING_PROTOCOLS:
            self._release(connection)
        return response

    def _release(self, connection: ServerConnection) -> None:
        pending = self._pending.pop(connection, None)
        if pending is not None:
            self.admission.release(pending.signed)

    async def _handler(self, connection: ServerConnection) -> None:
        pending = self._pending.get(connection)
        if pending is None:
            await connection.close(code=1008)
            return
        pending.claimed = True
        self.metrics["upgraded"] += 1
        session = _Session(self, connection, pending)
        try:
            await session.run()
        finally:
            self._release(connection)

    async def serve(self, host: str, port: int) -> Server:
        if self._server is not None:
            raise RuntimeError("server already started")
        self._server = await serve(
            self._handler, host, port, process_request=self._process_request,
            process_response=self._process_response, compression=None, ping_interval=None,
            open_timeout=self.limits.open_seconds, close_timeout=self.limits.close_seconds,
            max_size=self.limits.max_message_bytes, max_queue=8, write_limit=8_192,
            server_header=None, logger=_TRANSPORT_LOG,
        )
        return self._server

    async def shutdown(self) -> None:
        self.admission.draining = True
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            await asyncio.gather(*self._watchers)


class _Session:
    def __init__(self, app: AudioHookServer, ws: ServerConnection, pending: _Pending) -> None:
        self.app = app
        self.ws = ws
        self.signed = pending.signed
        self.profile = pending.profile
        self.probe_only = pending.probe_only
        self.limits = app.limits
        self.loop = asyncio.get_running_loop()
        self.started = self.loop.time()
        self.client_seq = 0
        self.server_seq = 0
        self.server_ack = 0
        self.position = Decimal(0)
        self.probe = False
        self.paused = False
        self.client_closed = False
        self.closed_sent = False
        self.provider: Provider | None = None
        self.input_queue: asyncio.Queue[bytes] = asyncio.Queue(self.limits.input_queue_frames)
        self.playback = PlaybackBuffer(self.limits.playback_bytes)
        self.write_lock = asyncio.Lock()
        self.playback_generation = 0
        self.audio_turn = False
        self.turn_done = True
        self.playback_started = False
        self.inflight_playback = False
        self.last_send_at: float | None = None
        self.calls: set[str] = set()
        self.tool_specs: tuple[ToolSpec, ...] = ()
        self.usage: Counter = Counter()
        self.received_samples = 0
        self.provider_start_ms: int | None = None
        self.first_audio_ms: int | None = None
        self.barge_ins = 0
        self.cleanup = "not_started"
        self.tool_metrics: list[dict] = []

    def _control(self, raw: str | bytes) -> tuple[str, dict]:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > self.limits.max_control_bytes:
            raise _SessionFailure("invalid_control")
        try:
            message = json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
            if not isinstance(message, dict):
                raise ValueError
            if parse_uuid(message.get("id")) != self.signed.session_id:
                raise _SessionFailure("session_mismatch", "unauthorized")
        except (ValueError, RecursionError):
            raise _SessionFailure("invalid_control") from None
        if message.get("version") != "2":
            raise _SessionFailure("unsupported_version")
        seq, ack = message.get("seq"), message.get("serverseq")
        if type(seq) is not int or seq != self.client_seq + 1:
            raise _SessionFailure("invalid_sequence")
        if type(ack) is not int or not self.server_ack <= ack <= self.server_seq:
            raise _SessionFailure("invalid_ack")
        kind, payload = message.get("type"), message.get("parameters")
        if not isinstance(kind, str) or len(kind) > 40 or not isinstance(payload, dict) or len(payload) > 32:
            raise _SessionFailure("invalid_control")
        optional_position = kind in ("playback_started", "playback_completed", "dtmf")
        position = self.position if optional_position and "position" not in message else _duration(message.get("position"))
        if position < self.position:
            raise _SessionFailure("invalid_position")
        self.client_seq, self.server_ack, self.position = seq, ack, position
        return kind, payload

    async def _send(self, kind: str, payload: dict) -> None:
        async with asyncio.timeout(self.limits.operation_seconds), self.write_lock:
            self.server_seq += 1
            await self.ws.send(json.dumps({
                "version": "2", "id": str(self.signed.session_id), "type": kind,
                "seq": self.server_seq, "clientseq": self.client_seq, "parameters": payload,
            }, separators=(",", ":"), allow_nan=False))

    def _validate_open(self, payload: dict) -> dict:
        try:
            organization = parse_uuid(payload.get("organizationId"))
            if organization != self.signed.organization_id:
                raise _SessionFailure("organization_mismatch", "unauthorized")
            conversation = parse_uuid(payload.get("conversationId"), allow_null=True)
            participant = payload.get("participant")
            if participant is not None and not isinstance(participant, dict):
                raise ValueError
            participant_id = parse_uuid(participant.get("id"), allow_null=True) if participant is not None else None
        except ValueError:
            raise _SessionFailure("invalid_open") from None
        probe = conversation.int == 0
        if probe != (participant_id is not None and participant_id.int == 0):
            raise _SessionFailure("invalid_probe_identifiers")
        if self.probe_only and not probe:
            raise _SessionFailure("probe_route_only", "unauthorized")
        self.probe = probe
        if payload.get("continuedSessions", []) or payload.get("customConfig", {}) != {}:
            raise _SessionFailure("unsupported_open_parameter")
        media = payload.get("media")
        if not isinstance(media, list) or not 1 <= len(media) <= 16:
            raise _SessionFailure("unsupported_media")
        selected = next((
            offer for offer in media
            if isinstance(offer, dict) and type(offer.get("rate")) is int and offer == _MEDIA
        ), None)
        if selected is None:
            raise _SessionFailure("unsupported_media")
        language = payload.get("language")
        request_languages = payload.get("supportedLanguages", False)
        if type(request_languages) is not bool or (language is not None and not _locale(language)):
            raise _SessionFailure("unsupported_language")
        raw_inputs = payload.get("inputVariables", {})
        if not isinstance(raw_inputs, dict) or len(raw_inputs) > 24 or any(
            not isinstance(value, str) or len(key) > 80 or len(value) > 1024
            for key, value in raw_inputs.items()
        ):
            raise _SessionFailure("invalid_input_variables")
        if not self.probe or raw_inputs:
            try:
                self.profile = self.app.input_resolver(self.profile, raw_inputs)
            except ProfileSelectionError as error:
                raise _SessionFailure(str(error)) from None
            except ValueError:
                raise _SessionFailure("invalid_input_variables") from None
        languages = self.profile.options.get("allowed_languages", (self.profile.language,))
        if language is not None and language.casefold() not in {locale.casefold() for locale in languages}:
            raise _SessionFailure("unsupported_language")
        response: dict = {"media": [selected], "startPaused": False}
        if request_languages:
            response["supportedLanguages"] = list(languages)
        return response

    def _accept_close(self, payload: dict) -> None:
        reason = payload.get("reason")
        if not isinstance(reason, str) or reason not in _CLOSE_REASONS:
            raise _SessionFailure("invalid_close")
        self.client_closed = True

    async def _open(self) -> bool:
        async with asyncio.timeout(self.limits.open_seconds):
            kind, payload = self._control(await self.ws.recv())
            if kind == "close":
                self._accept_close(payload)
                return False
            if kind != "open":
                raise _SessionFailure("expected_open")
            opened = self._validate_open(payload)
            if not self.probe and not await self._start_provider():
                return False
            await self._send("opened", opened)
        return True

    async def _start_provider(self) -> bool:
        started = self.loop.time()
        try:
            self.provider = self.app.provider_factory(self.profile.vendor, self.profile.model)
            external_specs = self.app.tools.specs if self.app.tools is not None else ()
            allowed = self.profile.options.get("tools")
            if allowed is not None:
                external_specs = tuple(spec for spec in external_specs if spec.name in allowed)
            allow_controls = self.app.enable_call_controls and self.profile.options.get("call_controls", True) is True
            builtin_specs = tuple(
                ToolSpec(name, description, (_SUMMARY_INPUT if self.app.summary_enabled else _EMPTY_INPUT).copy())
                for name, description in _CALL_CONTROLS.items()
            ) if allow_controls else ()
            names = tuple(spec.name for spec in (*external_specs, *builtin_specs))
            if len(set(names)) != len(names) or any(spec.name in _CALL_CONTROLS for spec in external_specs):
                raise ValueError("conflicting tool configuration")
            self.tool_specs = (*external_specs, *builtin_specs)
            async with asyncio.timeout(self.limits.provider_start_seconds):
                return await self._race_provider_start()
        except (TimeoutError, ProviderError, ValueError):
            raise _SessionFailure("provider_start_failed") from None
        finally:
            self.provider_start_ms = round((self.loop.time() - started) * 1000)

    async def _race_provider_start(self) -> bool:
        assert self.provider is not None
        start = asyncio.create_task(self.provider.start(self.profile, self.tool_specs))
        read = asyncio.create_task(self.ws.recv())
        try:
            done, _ = await asyncio.wait((start, read), return_when=asyncio.FIRST_COMPLETED)
            if read in done:
                kind, payload = self._control(read.result())
                if kind != "close":
                    raise _SessionFailure("unexpected_during_open")
                self._accept_close(payload)
                return False
            start.result()
            self.app.metrics["provider_started"] += 1
            return True
        finally:
            for task in (start, read):
                if not task.done():
                    task.cancel()
            await asyncio.gather(start, read, return_exceptions=True)

    async def _read(self) -> _Terminal:
        while True:
            try:
                async with asyncio.timeout(self.limits.idle_seconds):
                    raw = await self.ws.recv()
            except TimeoutError:
                raise _SessionFailure("client_idle") from None
            if isinstance(raw, bytes):
                self._receive_audio(raw)
                continue
            kind, payload = self._control(raw)
            if kind == "close":
                self._accept_close(payload)
                return _Terminal("client_closed")
            if kind == "error":
                self._validate_client_error(payload)
                raise _SessionFailure("client_error")
            if kind == "ping":
                if "rtt" in payload:
                    _duration(payload["rtt"])
                await self._send("pong", {})
                continue
            await self._notification(kind, payload)

    def _receive_audio(self, raw: bytes) -> None:
        if not raw or len(raw) > self.limits.max_message_bytes or self.paused:
            raise _SessionFailure("invalid_audio")
        self.received_samples += len(raw)
        if not self.probe:
            try:
                self.input_queue.put_nowait(raw)
            except asyncio.QueueFull:
                raise _SessionFailure("input_overflow") from None
            self.app.metrics["audio_in_bytes"] += len(raw)

    @staticmethod
    def _validate_client_error(payload: dict) -> None:
        code, message = payload.get("code"), payload.get("message")
        if type(code) is not int or not 400 <= code <= 599 or not isinstance(message, str):
            raise _SessionFailure("invalid_client_error")
        if "retryAfter" in payload:
            _duration(payload["retryAfter"])

    async def _notification(self, kind: str, payload: dict) -> None:
        if kind == "paused":
            if payload:
                raise _SessionFailure("invalid_pause")
            self.paused = True
            while not self.input_queue.empty():
                self.input_queue.get_nowait()
            await self._barge_in(emit=False)
        elif kind in ("resumed", "discarded"):
            start = _duration(payload.get("start"))
            skipped = _duration(payload.get("discarded"))
            if start + skipped != self.position:
                raise _SessionFailure("invalid_position")
            if kind == "resumed":
                self.paused = False
        elif kind == "update":
            value = payload.get("language")
            if value is not None and (not _locale(value) or value.casefold() != self.profile.language.casefold()):
                raise _SessionFailure("unsupported_language")
        elif kind in ("playback_started", "playback_completed"):
            if payload:
                raise _SessionFailure("invalid_playback_control")
            self.playback_started = kind == "playback_started"
        elif kind == "dtmf":
            digit = payload.get("digit")
            if not isinstance(digit, str) or not re.fullmatch(r"[0-9*#]", digit):
                raise _SessionFailure("invalid_dtmf")
        else:
            raise _SessionFailure("unexpected_message")

    async def _send_provider_audio(self) -> None:
        assert self.provider is not None
        while True:
            audio = await self.input_queue.get()
            try:
                async with asyncio.timeout(self.limits.operation_seconds):
                    await self.provider.send_audio(audio)
            except (ProviderError, TimeoutError):
                raise _SessionFailure("provider_audio_send_failed") from None

    async def _send_playback(self) -> None:
        while True:
            frame = await self.playback.next_frame()
            generation = self.playback_generation
            self.inflight_playback = True
            try:
                async with asyncio.timeout(self.limits.operation_seconds), self.write_lock:
                    if generation != self.playback_generation or self.client_closed or self.paused:
                        continue
                    await self.ws.send(frame)
                    if generation == self.playback_generation:
                        self.playback.mark_sent(frame)
                    self.last_send_at = self.loop.time()
                    if self.first_audio_ms is None:
                        self.first_audio_ms = round((self.last_send_at - self.started) * 1000)
                    self.app.metrics["audio_out_bytes"] += len(frame)
            finally:
                self.inflight_playback = False

    async def _barge_in(self, *, emit: bool = True) -> None:
        if not self.audio_turn:
            return
        self.audio_turn = False
        if self.turn_done and self._playback_drained():
            return
        self.turn_done = True
        self.playback_generation += 1
        played = self.playback.clear()
        if emit and (played or self.playback_started):
            self.barge_ins += 1
            await self._send("event", {"entities": [{"type": "barge_in", "data": {}}]})
        if self.provider is not None:
            async with asyncio.timeout(self.limits.operation_seconds):
                await self.provider.interrupt(played)

    def _buffer_audio(self, audio: Audio) -> None:
        if self.paused:
            return
        if self.turn_done and self.playback.pending_bytes == 0 and not self.inflight_playback:
            self.playback.reset_turn()
        self.turn_done = False
        self.audio_turn = True
        try:
            self.playback.push(audio.pcmu)
        except (ValueError, BufferError):
            raise _SessionFailure("invalid_provider_audio") from None

    @staticmethod
    def _usage_counters(counters: dict) -> dict[str, int | float]:
        safe = {}
        for field in USAGE_FIELDS & counters.keys():
            value = counters[field]
            if type(value) in (float, int) and 0 <= value <= 10**12 and math.isfinite(value):
                safe[field] = value
        return safe

    def _on_turn_done(self) -> None:
        self.turn_done = True
        self.playback.flush_tail()

    async def _tool(self, call: ToolCall) -> _Terminal | None:
        assert self.provider is not None
        if (
            not isinstance(call.call_id, str) or not _CALL_ID.fullmatch(call.call_id)
            or call.call_id in self.calls or len(self.calls) >= self.limits.max_tool_calls
            or call.name not in {spec.name for spec in self.tool_specs} or not isinstance(call.arguments, dict)
        ):
            raise _SessionFailure("invalid_tool_call")
        self.calls.add(call.call_id)
        if call.name in _CALL_CONTROLS:
            if call.arguments.keys() - ({"summary"} if self.app.summary_enabled else set()):
                raise _SessionFailure("invalid_tool_arguments")
            summary = self._safe_summary(call.arguments.get("summary"))
            if self.app.debug:
                self.tool_metrics.append({"name": call.name, "elapsed_ms": 0, "outcome": "completed"})
            return _Terminal("completed", call.name == "request_human", summary)
        assert self.app.tools is not None
        started = self.loop.time()
        outcome = "completed"
        try:
            async with asyncio.timeout(self.limits.tool_seconds):
                result = await self.app.tools.invoke(call.name, call.arguments)
        except Exception:
            result = {"error": "tool_unavailable"}
            outcome = "unavailable"
        finally:
            if self.app.debug:
                self.tool_metrics.append({"name": call.name, "elapsed_ms": round((self.loop.time() - started) * 1000),
                                          "outcome": outcome})
        async with asyncio.timeout(self.limits.operation_seconds):
            await self.provider.tool_result(call.call_id, call.name, result)
        return None

    async def _events(self) -> _Terminal:
        assert self.provider is not None
        events = self.provider.events()
        async for event in events:
            terminal: _Terminal | None = None
            if isinstance(event, Audio):
                self._buffer_audio(event)
            elif isinstance(event, SpeechStarted):
                await self._barge_in()
            elif isinstance(event, Usage):
                self.usage.update(self._usage_counters(event.counters))
            elif isinstance(event, TurnDone):
                self._on_turn_done()
            elif isinstance(event, ToolCall):
                terminal = await self._tool(event)
            elif isinstance(event, Completed) and type(event.escalation_required) is bool:
                terminal = _Terminal("completed", event.escalation_required)
            else:
                raise _SessionFailure("invalid_provider_event")
            if terminal is not None:
                await self._play_final_audio(events, terminal)
                return terminal
        raise _SessionFailure("provider_disconnected")

    def _playback_drained(self) -> bool:
        recent_audio = self.last_send_at is not None and self.loop.time() < self.last_send_at + 160 / PCMU_RATE
        return not (self.playback.pending_bytes or self.inflight_playback or self.playback_started or recent_audio)

    async def _play_final_audio(self, events: AsyncIterator[ProviderEvent], result: _Terminal) -> None:
        assert self.provider is not None
        key = "escalation_prompt" if result.completed else "success_prompt"
        text = self.profile.options.get(key) or self.app.farewell_text
        try:
            async with asyncio.timeout(self.limits.playback_seconds):
                if text and await self.provider.farewell(text):
                    async for event in events:
                        if isinstance(event, Audio):
                            self._buffer_audio(event)
                        elif isinstance(event, Usage):
                            self.usage.update(self._usage_counters(event.counters))
                        elif isinstance(event, SpeechStarted):
                            await self._barge_in()
                        elif isinstance(event, TurnDone):
                            break
                self._on_turn_done()
                while not self._playback_drained():
                    await asyncio.sleep(0.01)
        except TimeoutError:
            self.app.metrics["playback_deadline"] += 1

    async def _active(self) -> _Terminal:
        tasks = [asyncio.create_task(self._read())]
        if self.provider is not None:
            tasks.extend((
                asyncio.create_task(self._events()), asyncio.create_task(self._send_provider_audio()),
                asyncio.create_task(self._send_playback()),
            ))
        try:
            remaining = max(0, self.limits.max_session_seconds - (self.loop.time() - self.started))
            complete, _ = await asyncio.wait(tasks, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
            if not complete:
                raise _SessionFailure("session_deadline")
            for task in tasks:
                if task in complete:
                    result = task.result()
                    if isinstance(result, _Terminal):
                        return result
            raise _SessionFailure("session_worker_stopped")
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _provider_close(self) -> None:
        provider, self.provider = self.provider, None
        if provider is not None:
            try:
                async with asyncio.timeout(self.limits.operation_seconds):
                    await provider.close()
            except Exception:
                self.cleanup = "failed"
                self.app.metrics["provider_cleanup_failed"] += 1
            else:
                self.cleanup = "closed"

    async def _terminated(self) -> None:
        async with asyncio.timeout(self.limits.close_seconds):
            while not self.client_closed:
                raw = await self.ws.recv()
                if isinstance(raw, str):
                    kind, payload = self._control(raw)
                    if kind == "close":
                        self._accept_close(payload)
                    elif kind == "ping":
                        await self._send("pong", {})
            await self._provider_close()
            await self._send("closed", {})
            self.closed_sent = True
            await self.ws.wait_closed()

    @staticmethod
    def _safe_summary(value: object) -> str | None:
        if (isinstance(value, str) and 0 < len(value) <= 240 and value.isprintable() and "@" not in value
            and re.search(r"\d[\d()+ .-]{5,}\d", value) is None):
            return value.strip() or None
        return None

    async def _output(self, escalate: bool, terminal_summary: str | None) -> dict[str, str]:
        output = {
            "ESCALATION_REQUIRED": "true" if escalate else "false",
            "ESCALATION_REASON": "caller_requested_agent" if escalate else "",
            "CONVERSATION_DURATION": format(
                max(self.position, Decimal(self.received_samples) / PCMU_RATE), ".6f",
            ).rstrip("0").rstrip("."),
        }
        if self.app.summary_enabled and self.provider is not None:
            output["COMPLETION_SUMMARY"] = "Escalation requested." if escalate else "Request resolved."
            if terminal_summary is None:
                try:
                    async with asyncio.timeout(self.limits.summary_seconds):
                        summary = await self.provider.summarize()
                    if isinstance(summary, Summary):
                        self.app.metrics.update({
                            f"summary_{name.lower()}": value for name, value in self._usage_counters(summary.usage).items()
                        })
                        terminal_summary = self._safe_summary(summary.text)
                except (TimeoutError, ProviderError):
                    pass
                if terminal_summary is None:
                    self.app.metrics["summary_unavailable"] += 1
            if terminal_summary is not None:
                output["CONVERSATION_SUMMARY"] = terminal_summary
        if self.app.include_usage:
            output.update({name: format(value, ".6f").rstrip("0").rstrip(".") for name, value in self.usage.items()})
        return output

    async def run(self) -> None:
        code = "transport_closed"
        escalated = None
        try:
            try:
                if await self._open():
                    result = await self._active()
                    code = result.code
                    if result.completed is not None:
                        escalated = result.completed
                        await self._send("disconnect", {
                            "reason": "completed", "outputVariables": await self._output(result.completed, result.summary),
                        })
                else:
                    code = "client_closed"
            except (_SessionFailure, ProviderError, TimeoutError) as error:
                failure = error if isinstance(error, _SessionFailure) else _SessionFailure("call_unavailable")
                code = failure.code
                await self._send("disconnect", {"reason": failure.reason, "info": code})
            except ConnectionClosed:
                return
            except Exception:
                code = "session_failed"
                await self._send("disconnect", {"reason": "error", "info": code})
            await self._terminated()
        except TimeoutError:
            self.app.metrics["close_deadline"] += 1
        except (ConnectionClosed, _SessionFailure):
            pass
        finally:
            await self._provider_close()
            if self.probe:
                self.app.metrics["probe_closed" if code == "client_closed" and self.closed_sent else "probe_failed"] += 1
            else:
                self.app.metrics[code] += 1
                if self.closed_sent:
                    self.app.metrics["close_exchange_completed"] += 1
                elapsed = round((self.loop.time() - self.started) * 1000)
                if self.app.debug:
                    _LOG.info(json.dumps({
                        "event": "session_finished", "code": code, "elapsed_ms": elapsed,
                        "profile": self.profile.options.get("profile_name"), "vendor": self.profile.vendor,
                        "model": self.profile.model, "voice": self.profile.voice, "provider_cleanup": self.cleanup,
                        "provider_start_ms": self.provider_start_ms, "time_to_first_audio_ms": self.first_audio_ms,
                        "barge_ins": self.barge_ins, "escalated": escalated, "tools": self.tool_metrics,
                        "usage": self._usage_counters(self.usage), "close_exchange_complete": self.closed_sent,
                    }))
                else:
                    _LOG.info("session_finished code=%s elapsed_ms=%d", code, elapsed)
