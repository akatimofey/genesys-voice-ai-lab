"""Original synthetic Genesys request and message fixtures for LOCAL tests."""

import base64
import hashlib
import hmac
import json
from uuid import UUID, uuid4

from websockets.datastructures import Headers

from voice_ai_lab.contracts import ProviderConfig
from voice_ai_lab.security import IngressConfig

AUTHORITY = "lab.invalid"
PATH = "/audiohook/lab-openai"
PROBE_PATH = "/audiohook"
ORGANIZATION = "6a348a20-cfed-48cc-8da7-6705306c76d4"
API_KEY = "local-disposable-test-key"
SECRET = bytes(range(32))
NOW = 1_798_000_000
ZERO = str(UUID(int=0))
MEDIA = {"type": "audio", "format": "PCMU", "channels": ["external"], "rate": 8000}
PROFILE = ProviderConfig("openai", "gpt-realtime-2.1", "marin", "synthetic-provider-only")


class FixtureClock:
    def __init__(self) -> None:
        self.wall = float(NOW)
        self.monotonic = 100.0

    def tick(self, seconds: float) -> None:
        self.wall += seconds
        self.monotonic += seconds


def ingress(*, profile: ProviderConfig = PROFILE, **kwargs) -> IngressConfig:
    return IngressConfig(AUTHORITY, ORGANIZATION, API_KEY, SECRET, {PATH: profile}, **kwargs)


def signed_headers(
    session_id: str,
    *,
    now: float = NOW,
    created: int | None = None,
    expires: int | None = None,
    path: str = PATH,
    authority: str = AUTHORITY,
    organization: str = ORGANIZATION,
    nonce: bytes | None = None,
    api_key: str = API_KEY,
    signing_key: bytes = SECRET,
    key_id: str | None = None,
    correlation: str | None = None,
    coverage: tuple[str, ...] | None = None,
) -> Headers:
    fields = {
        "audiohook-session-id": session_id,
        "audiohook-correlation-id": correlation or str(uuid4()),
        "audiohook-organization-id": organization,
        "x-api-key": api_key,
    }
    components = {"@request-target": path, "@authority": authority, **fields}
    covered = coverage if coverage is not None else tuple(components)
    if nonce is None:
        nonce = uuid4().bytes
    encoded_nonce = base64.b64encode(nonce).decode("ascii").rstrip("=")
    issued = int(now) if created is None else created
    expiration = issued + 30 if expires is None else expires
    inner_list = " ".join(json.dumps(name) for name in covered)
    params = (
        f'({inner_list});created={issued};keyid="{key_id or api_key}";'
        f'expires={expiration};alg="hmac-sha256";nonce="{encoded_nonce}"'
    )
    lines = [f'{json.dumps(name)}: {components[name]}' for name in covered]
    lines.append(f'"@signature-params": {params}')
    signature = hmac.new(signing_key, "\n".join(lines).encode("ascii"), hashlib.sha256).digest()
    return Headers({
        **fields,
        "signature-input": f"lab={params}",
        "signature": f"lab=:{base64.b64encode(signature).decode('ascii')}:",
    })


def control(
    session_id: str,
    kind: str,
    seq: int,
    ack: int,
    parameters: dict,
    *,
    position: str = "PT0S",
    version: str = "2",
) -> str:
    return json.dumps({
        "version": version, "id": session_id, "type": kind, "seq": seq,
        "serverseq": ack, "parameters": parameters, "position": position,
    })


def open_parameters(*, probe: bool = False, **overrides) -> dict:
    return {
        "organizationId": ORGANIZATION,
        "conversationId": ZERO if probe else str(uuid4()),
        "participant": {
            "id": ZERO if probe else str(uuid4()), "ani": "SYNTHETIC_ANI_VALUE",
            "aniName": "SYNTHETIC_ANI_NAME", "dnis": "SYNTHETIC_DNIS_VALUE",
        },
        "language": None if probe else "en-US",
        "supportedLanguages": probe,
        "media": [MEDIA],
        "inputVariables": {} if probe else {"AI_VENDOR": "openai"},
        **overrides,
    }
