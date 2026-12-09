"""Exercise the local signed bridge with disposable material and generated PCMU only."""

import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path
from uuid import UUID, uuid4

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from voice_ai_lab.configuration import load_config


MEDIA = {"type": "audio", "format": "PCMU", "channels": ["external"], "rate": 8000}


def signed_headers(settings, path, session_id):
    organization = settings.organization_id
    key = settings.api_key
    headers = {
        "audiohook-organization-id": organization, "audiohook-session-id": str(session_id),
        "audiohook-correlation-id": str(uuid4()), "x-api-key": key,
    }
    fields = {"@request-target": path, "@authority": settings.authority, **headers}
    covered = "(" + " ".join(json.dumps(name) for name in fields) + ")"
    now = int(time.time())
    nonce = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
    params = f'{covered};keyid="{key}";alg="hmac-sha256";created={now};expires={now + 20};nonce="{nonce}"'
    canonical = "\n".join(f'"{name}": {value}' for name, value in fields.items())
    canonical += f'\n"@signature-params": {params}'
    mac = hmac.new(settings.signing_secret, canonical.encode(), hashlib.sha256).digest()
    headers["Signature-Input"] = f"lab={params}"
    headers["Signature"] = f"lab=:{base64.b64encode(mac).decode('ascii')}:"
    return headers


async def run_case(settings, case, profile=None):
    path = next(iter(settings.route_profiles)) if case != "probe" else settings.probe_paths[0]
    url = f"ws://{settings.authority}{path}"
    session_id = uuid4()
    remote = UUID(int=0) if case == "probe" else uuid4()
    async with connect(url, additional_headers=signed_headers(settings, path, session_id), proxy=None) as conn:
        outgoing = incoming = 0

        async def send(kind, values):
            nonlocal outgoing
            outgoing += 1
            await conn.send(json.dumps({
                "version": "2", "type": kind, "seq": outgoing, "serverseq": incoming,
                "id": str(session_id), "position": "PT0S", "parameters": values,
            }))

        async def receive(kind):
            nonlocal incoming
            event = json.loads(await asyncio.wait_for(conn.recv(), 5))
            incoming += 1
            assert event["seq"] == incoming and event["type"] == kind, (kind, event.get("type"))
            return event["parameters"]

        opening = {"organizationId": settings.organization_id, "conversationId": str(remote),
                   "participant": {"id": str(remote)}, "media": [MEDIA]}
        if case == "probe":
            opening["supportedLanguages"] = True
        else:
            opening["inputVariables"] = {"AI_PROFILE": profile} if profile is not None else {"AI_VENDOR": "openai"}
        await send("open", opening)
        opened = await receive("opened")
        assert opened["media"] == [MEDIA]
        if case == "probe":
            assert "en-US" in opened["supportedLanguages"]
        await send("ping", {})
        await receive("pong")
        if case != "probe":
            await conn.send(b"\xff" * 160)
            assert await asyncio.wait_for(conn.recv(), 5) == b"\xff" * 160
            await conn.send(b"\xff" * 160)
            event = await receive("event")
            assert event["entities"][0]["type"] == "barge_in"
            await conn.send(bytes(({"resolved": 255, "escalation": 254, "failure": 253}[case],)) * 160)
            result = await receive("disconnect")
            if case == "failure":
                assert result["reason"] == "error"
            else:
                assert result["reason"] == "completed"
                assert result["outputVariables"]["ESCALATION_REQUIRED"] == str(case == "escalation").lower()
        await send("close", {"reason": "end"})
        await receive("closed")


async def smoke(settings, all_profiles=False):
    route = next(iter(settings.route_profiles))
    try:
        async with connect(f"ws://{settings.authority}{route}", proxy=None):
            raise AssertionError("unsigned upgrade accepted")
    except InvalidStatus as error:
        assert error.response.status_code == 401
    print("PASS unsigned handshake rejected")
    for case in ("probe", "resolved", "escalation", "failure"):
        await run_case(settings, case)
        print(f"PASS {case}")
    if all_profiles:
        assert len(settings.profiles) == 6
        for name in settings.profiles:
            await run_case(settings, "resolved", name)
            print(f"PASS profile {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--all-profiles", action="store_true", help="Exercise all six named synthetic profiles.")
    args = parser.parse_args()
    config = load_config(args.config)
    if config.mode != "local_fake" or not config.probe_paths:
        raise SystemExit("Synthetic smoke requires the LOCAL fake profile including its probe route.")
    asyncio.run(smoke(config, args.all_profiles))
