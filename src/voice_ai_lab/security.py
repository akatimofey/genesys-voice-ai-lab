"""Verify the Genesys draft-11 HTTP message signature before WebSocket upgrade."""

from __future__ import annotations

import base64
import binascii
import hmac
import re
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from heapq import heappop, heappush
from types import MappingProxyType
from uuid import UUID

from websockets.datastructures import Headers

from .contracts import ProviderConfig

_NULL_UUID = UUID(int=0)
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_ROUTE = re.compile(r"/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+){0,4}")
_AUTHORITY = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::[1-9][0-9]{0,4})?")
_API_KEY = re.compile(r"[a-zA-Z0-9+/_-]{1,253}={0,2}")
_LABEL = r"[a-z*][a-z0-9_.*-]{0,31}"
_COMPONENT = r"(?:@[a-z][a-z0-9-]*|[a-z][a-z0-9_-]*)"
_INPUT = re.compile(rf"({_LABEL})=\(( *\"{_COMPONENT}\"(?: +\"{_COMPONENT}\")* *)\)(.*)")
_BYTE_SEQUENCE = re.compile(rf"({_LABEL})=:([A-Za-z0-9+/]{{43}}=?):")
_PARAMETER = re.compile(rf"; *({_LABEL})=(\"[ !#-\[\]-~]*\"|-?[0-9]{{1,15}}|\?[01])")
_PRINTABLE = re.compile(r"[\x20-\x7e]+")
_REQUIRED = frozenset({
    "@request-target", "@authority", "audiohook-organization-id",
    "audiohook-session-id", "audiohook-correlation-id", "x-api-key",
})


class AuthenticationError(ValueError):
    """Generic rejection of an untrusted request."""


class AdmissionUnavailable(RuntimeError):
    """The configured global limit or restart fence is active."""


def parse_uuid(value: object, *, allow_null: bool = False) -> UUID:
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ValueError("invalid UUID")
    parsed = UUID(value)
    if parsed == _NULL_UUID and not allow_null:
        raise ValueError("invalid UUID")
    return parsed


def _decode_octets(value: str, *, urlsafe: bool = False) -> bytes:
    pattern = r"[A-Za-z0-9+/_-]+={0,2}" if urlsafe else r"[A-Za-z0-9+/]+={0,2}"
    if not re.fullmatch(pattern, value) or not 1 <= len(value) <= 512:
        raise ValueError("invalid encoded octets")
    try:
        padded = value + "=" * (-len(value) % 4) if "=" not in value else value
        decoded = base64.b64decode(padded, altchars=b"-_" if urlsafe else None, validate=True)
    except binascii.Error:
        raise ValueError("invalid encoded octets") from None
    canonical = base64.b64encode(decoded).decode("ascii")
    if value.translate(str.maketrans("-_", "+/")) not in (canonical, canonical.rstrip("=")):
        raise ValueError("invalid encoded octets")
    return decoded


def decode_signing_secret(value: str) -> bytes:
    """Load padded or unpadded Genesys client-secret material."""
    secret = _decode_octets(value)
    if not 16 <= len(secret) <= 256:
        raise ValueError("invalid signing secret size")
    return secret


@dataclass(frozen=True, slots=True)
class IngressConfig:
    authority: str
    organization_id: str | UUID
    api_key: str = field(repr=False)
    signing_secret: bytes = field(repr=False)
    route_profiles: Mapping[str, ProviderConfig] = field(repr=False)
    probe_paths: tuple[str, ...] = ()
    freshness_seconds: int = 60
    clock_skew_seconds: int = 5
    max_live_sessions: int = 4
    max_replays: int = 1024
    attempt_burst: int = 16
    attempts_per_second: int = 8

    def __post_init__(self) -> None:
        if not _AUTHORITY.fullmatch(self.authority):
            raise ValueError("invalid ingress authority")
        _, separator, port = self.authority.partition(":")
        if separator and int(port) > 65535:
            raise ValueError("invalid ingress authority")
        organization = parse_uuid(str(self.organization_id))
        if not _API_KEY.fullmatch(self.api_key) or not isinstance(self.signing_secret, bytes):
            raise ValueError("invalid ingress credentials")
        if not 16 <= len(self.signing_secret) <= 256:
            raise ValueError("invalid signing secret size")
        profile_paths = dict(self.route_profiles)
        paths = (*profile_paths, *self.probe_paths)
        if not profile_paths or len(paths) > 32 or len(set(paths)) != len(paths):
            raise ValueError("invalid ingress route configuration")
        if any(not _ROUTE.fullmatch(path) or path in ("/healthz", "/readyz") for path in paths):
            raise ValueError("invalid ingress route")
        bounds = (
            (self.freshness_seconds, 1, 120), (self.clock_skew_seconds, 0, 30),
            (self.max_live_sessions, 1, 64), (self.max_replays, self.max_live_sessions, 100000),
            (self.attempt_burst, 1, 1000), (self.attempts_per_second, 1, 1000),
        )
        if any(type(value) is not int or not minimum <= value <= maximum for value, minimum, maximum in bounds):
            raise ValueError("invalid ingress limits")
        object.__setattr__(self, "organization_id", organization)
        object.__setattr__(self, "route_profiles", MappingProxyType(profile_paths))
        object.__setattr__(self, "probe_paths", tuple(self.probe_paths))


@dataclass(frozen=True, slots=True)
class SignedRequest:
    organization_id: UUID
    session_id: UUID
    nonce: bytes = field(repr=False)
    created: int
    expires: int


def single_header(headers: Headers, name: str, *, max_length: int = 256) -> str:
    values = headers.get_all(name)
    if len(values) != 1 or len(values[0]) > max_length:
        raise AuthenticationError("invalid request")
    value = values[0].strip(" \t")
    if not _PRINTABLE.fullmatch(value):
        raise AuthenticationError("invalid request")
    return value


def _parse_signature_input(raw: str) -> tuple[str, list[str], dict[str, str], str]:
    match = _INPUT.fullmatch(raw)
    if not match:
        raise AuthenticationError("invalid request")
    label, component_list, suffix = match.groups()
    components = [value[1:-1] for value in component_list.split()]
    covered = set(components)
    if not _REQUIRED <= covered or len(covered) != len(components) or len(components) > 16:
        raise AuthenticationError("invalid request")
    params: dict[str, str] = {}
    offset = 0
    serialized = "(" + " ".join(f'"{name}"' for name in components) + ")"
    while offset < len(suffix):
        parameter = _PARAMETER.match(suffix, offset)
        if not parameter or len(params) >= 16:
            raise AuthenticationError("invalid request")
        name, value = parameter.groups()
        if name in params:
            raise AuthenticationError("invalid request")
        params[name] = value
        serialized += f";{name}={value}"
        offset = parameter.end()
    return label, components, params, serialized


class SignatureVerifier:
    def __init__(self, config: IngressConfig) -> None:
        self.config = config
        self._dummy_signing_key = secrets.token_bytes(len(config.signing_secret))

    def _value(self, name: str, headers: Headers, path: str) -> str:
        if name in ("@request-target", "@path"):
            return path
        if name == "@authority":
            return single_header(headers, "host")
        if name == "@method":
            return "GET"
        if name.startswith("@") or name in ("signature", "signature-input"):
            raise AuthenticationError("invalid request")
        return single_header(headers, name, max_length=1024)

    def verify(self, path: str, headers: Headers, now: float) -> SignedRequest:
        label, components, params, canonical_params = _parse_signature_input(
            single_header(headers, "signature-input", max_length=2048)
        )
        signature = _BYTE_SEQUENCE.fullmatch(single_header(headers, "signature"))
        if not signature or signature[1] != label:
            raise AuthenticationError("invalid request")
        values = {name: self._value(name, headers, path) for name in components}
        secret_known = hmac.compare_digest(params.get("keyid", ""), f'"{self.config.api_key}"')
        signing_key = self.config.signing_secret if secret_known else self._dummy_signing_key
        signature_base = "\n".join([
            *(f'"{name}": {value}' for name, value in values.items()),
            f'"@signature-params": {canonical_params}',
        ])
        try:
            sent_digest = _decode_octets(signature[2])
            expected_digest = hmac.digest(signing_key, signature_base.encode("ascii"), "sha256")
            valid = hmac.compare_digest(sent_digest, expected_digest)
            if not (valid and secret_known and params.get("alg") == '"hmac-sha256"'):
                raise AuthenticationError("invalid request")
            if values["@authority"] != self.config.authority:
                raise AuthenticationError("invalid request")
            if not hmac.compare_digest(values["x-api-key"], self.config.api_key):
                raise AuthenticationError("invalid request")
            nonce = params["nonce"]
            if not nonce.startswith('"') or not nonce.endswith('"'):
                raise AuthenticationError("invalid request")
            nonce_octets = _decode_octets(nonce[1:-1], urlsafe=True)
            created = int(params["created"])
            expires = int(params["expires"])
            organization = parse_uuid(values["audiohook-organization-id"])
            session = parse_uuid(values["audiohook-session-id"])
            parse_uuid(values["audiohook-correlation-id"])
        except (ValueError, KeyError):
            raise AuthenticationError("invalid request") from None
        skew = self.config.clock_skew_seconds
        if not (
            organization == self.config.organization_id and 16 <= len(nonce_octets) <= 128
            and 0 < expires - created <= self.config.freshness_seconds
            and created <= now + skew and expires + skew > now
        ):
            raise AuthenticationError("invalid request")
        return SignedRequest(organization, session, nonce_octets, created, expires)


class Admission:
    """Single-event-loop replay, rate and concurrency checks for one credential."""

    def __init__(
        self,
        config: IngressConfig,
        *,
        wall_clock: Callable[[], float] = time.time,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.verifier = SignatureVerifier(config)
        self._wall_clock = wall_clock
        self._monotonic_clock = monotonic_clock
        self._started_wall = wall_clock()
        self._started_monotonic = monotonic_clock()
        # All signatures previously admitted used created <= previous time + skew.
        # Refuse that entire created range after any process restart.
        self._cutover = int(self._started_wall + config.clock_skew_seconds) + 1
        self._last_wall = self._started_wall
        self._last_attempt = self._started_monotonic
        self._attempt_tokens = float(config.attempt_burst)
        self._active: dict[UUID, bytes] = {}
        self._seen: set[bytes] = set()
        self._expiry: list[tuple[float, bytes]] = []
        self.draining = False

    def _time(self, monotonic: float) -> float:
        self._last_wall = max(
            self._last_wall,
            self._wall_clock(),
            self._started_wall + monotonic - self._started_monotonic,
        )
        return self._last_wall

    @property
    def ready(self) -> bool:
        return not self.draining and self._time(self._monotonic_clock()) >= self._cutover

    @property
    def active_count(self) -> int:
        return len(self._active)

    def acquire(self, path: str, headers: Headers) -> SignedRequest:
        monotonic = self._monotonic_clock()
        now = self._time(monotonic)
        if self.draining or now < self._cutover:
            raise AdmissionUnavailable("ingress unavailable")
        self._attempt_tokens = min(
            self.config.attempt_burst,
            self._attempt_tokens + (monotonic - self._last_attempt) * self.config.attempts_per_second,
        )
        self._last_attempt = monotonic
        if self._attempt_tokens < 1:
            raise AdmissionUnavailable("ingress unavailable")
        self._attempt_tokens -= 1
        request = self.verifier.verify(path, headers, now)
        while self._expiry and self._expiry[0][0] <= now:
            _, expired_nonce = heappop(self._expiry)
            self._seen.remove(expired_nonce)
        if request.created < self._cutover or request.nonce in self._seen or request.session_id in self._active:
            raise AuthenticationError("invalid request")
        if len(self._active) >= self.config.max_live_sessions or len(self._seen) >= self.config.max_replays:
            raise AdmissionUnavailable("ingress unavailable")
        self._seen.add(request.nonce)
        heappush(self._expiry, (request.expires + self.config.clock_skew_seconds, request.nonce))
        self._active[request.session_id] = request.nonce
        return request

    def release(self, request: SignedRequest) -> None:
        if self._active.get(request.session_id) == request.nonce:
            del self._active[request.session_id]
