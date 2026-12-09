import base64
from uuid import uuid4

import pytest

from audiohook_fixtures import AUTHORITY, NOW, PATH, SECRET, FixtureClock, ingress, signed_headers
from voice_ai_lab.security import Admission, AdmissionUnavailable, AuthenticationError, SignatureVerifier, decode_signing_secret


def request(session_id=None, **options):
    headers = signed_headers(session_id or str(uuid4()), **options)
    headers["Host"] = options.get("authority", AUTHORITY)
    return headers


def test_signature_parameter_and_component_order_are_independent():
    verifier = SignatureVerifier(ingress())
    session = str(uuid4())
    coverage = (
        "@authority", "audiohook-correlation-id", "audiohook-session-id",
        "audiohook-organization-id", "x-api-key", "@request-target",
    )
    headers = request(session, coverage=coverage)
    assert str(verifier.verify(PATH, headers, NOW).session_id) == session


@pytest.mark.parametrize("options", (
    {"created": NOW - 36},
    {"created": NOW + 6},
    {"expires": NOW + 61},
    {"expires": NOW},
    {"nonce": b"short"},
    {"organization": "3cde9302-ef18-46c1-9215-1375a66dbb87"},
    {"correlation": "bad-id"},
    {"signing_key": b"Z" * 32},
    {"key_id": "different-key"},
    {"api_key": "different-key"},
    {"authority": "forwarded.invalid"},
    {"coverage": ("@authority", "@request-target", "x-api-key")},
))
def test_invalid_signatures_and_claims_are_generic(options):
    with pytest.raises(AuthenticationError, match="^invalid request$"):
        SignatureVerifier(ingress()).verify(PATH, request(**options), NOW)


@pytest.mark.parametrize("name", (
    "Host", "X-API-KEY", "Signature", "Signature-Input", "Audiohook-Session-Id",
    "Audiohook-Correlation-Id", "Audiohook-Organization-Id",
))
def test_no_coalescing_of_signed_duplicate_headers(name):
    headers = request()
    headers[name] = headers[name]
    with pytest.raises(AuthenticationError):
        SignatureVerifier(ingress()).verify(PATH, headers, NOW)


def test_forwarded_headers_do_not_replace_host_and_rewrites_invalidate_signature():
    verifier = SignatureVerifier(ingress())
    headers = request()
    headers["X-Forwarded-Host"] = "untrusted.invalid"
    verifier.verify(PATH, headers, NOW)
    with pytest.raises(AuthenticationError):
        verifier.verify(PATH + "?probe=1", headers, NOW)
    del headers["Host"]
    headers["X-Forwarded-Host"] = AUTHORITY
    with pytest.raises(AuthenticationError):
        verifier.verify(PATH, headers, NOW)


def test_rate_replay_active_session_capacity_and_reset():
    clock = FixtureClock()
    cfg = ingress(max_live_sessions=1, max_replays=2, attempt_burst=4, attempts_per_second=1)
    admission = Admission(cfg, wall_clock=lambda: clock.wall, monotonic_clock=lambda: clock.monotonic)
    assert not admission.ready
    clock.tick(6)
    assert admission.ready
    session = str(uuid4())
    headers = request(session, now=clock.wall)
    first = admission.acquire(PATH, headers)
    assert admission.active_count == 1
    with pytest.raises(AuthenticationError):
        admission.acquire(PATH, request(session, now=clock.wall))
    with pytest.raises(AdmissionUnavailable):
        admission.acquire(PATH, request(now=clock.wall))
    admission.release(first)
    assert admission.active_count == 0
    with pytest.raises(AuthenticationError):
        admission.acquire(PATH, headers)
    with pytest.raises(AdmissionUnavailable):
        admission.acquire(PATH, request(now=clock.wall))
    clock.tick(1)
    admission.release(admission.acquire(PATH, request(now=clock.wall)))
    clock.tick(1)
    with pytest.raises(AdmissionUnavailable):
        admission.acquire(PATH, request(now=clock.wall))
    clock.tick(36)
    admission.release(admission.acquire(PATH, request(now=clock.wall)))


def test_restart_refuses_signatures_created_during_previous_process_even_with_skew():
    clock = FixtureClock()
    cfg = ingress()
    previous = Admission(cfg, wall_clock=lambda: clock.wall, monotonic_clock=lambda: clock.monotonic)
    clock.tick(6)
    issued_in_future = request(now=clock.wall + cfg.clock_skew_seconds)
    previous.release(previous.acquire(PATH, issued_in_future))
    restarted = Admission(cfg, wall_clock=lambda: clock.wall, monotonic_clock=lambda: clock.monotonic)
    with pytest.raises(AdmissionUnavailable):
        restarted.acquire(PATH, issued_in_future)
    clock.tick(6)
    with pytest.raises(AuthenticationError):
        restarted.acquire(PATH, issued_in_future)
    restarted.release(restarted.acquire(PATH, request(now=clock.wall)))


def test_secret_decoder_checks_canonical_octets():
    padded = base64.b64encode(SECRET).decode("ascii")
    assert decode_signing_secret(padded) == decode_signing_secret(padded.rstrip("=")) == SECRET
    for bad in ("", "....", "dGVzdA==", padded[:-2] + "9=", padded[:-1] + "=="):
        with pytest.raises(ValueError):
            decode_signing_secret(bad)
