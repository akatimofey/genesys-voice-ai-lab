"""Eleven Realtime, using a per-session ephemeral credential."""

from collections.abc import Awaitable, Callable

from ..audio import MAX_AUDIO_BYTES as MAX_PCM_BYTES, StreamingResampler, pcm16_to_pcmu, pcmu_to_pcm16
from ..contracts import ProviderConfig, ProviderError, ToolSpec
from ._transport import audio_text, auth_header, json_object
from .openai_realtime import PCMU, OpenAIRealtimeProvider, require_paired_format

SUPPORTED_MODELS = frozenset({"eleven_realtime_v1_mini"})
_SECRET_URL = "https://api.elevenlabs.io/v1/convai/realtime/client_secrets"
_MAX_SECRET_BYTES = 32 * 1024
_PCM24 = {"type": "audio/pcm", "rate": 24000}
_PCM_OUTPUT = {"type": "audio/pcm"}
SecretMinter = Callable[[str, dict], Awaitable[str]]


async def mint_secret(api_key: str, session: dict) -> str:
    import httpx

    auth_header(api_key)
    headers = {"xi-api-key": api_key, "Accept-Encoding": "identity"}
    request = {"session": session, "expires_after": {"anchor": "created_at", "seconds": 600}}
    body = bytearray()
    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False, follow_redirects=False) as client:
            async with client.stream("POST", _SECRET_URL, headers=headers, json=request) as response:
                if response.status_code != 200:
                    raise ProviderError("provider_rejected")
                async for chunk in response.aiter_raw(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > _MAX_SECRET_BYTES:
                        raise ProviderError("provider_protocol")
    except httpx.TimeoutException:
        raise ProviderError("provider_timeout") from None
    except httpx.HTTPError:
        raise ProviderError("provider_unavailable") from None
    value = json_object(bytes(body), _MAX_SECRET_BYTES).get("value")
    if not isinstance(value, str):
        raise ProviderError("provider_protocol")
    return value


class ElevenLabsProvider(OpenAIRealtimeProvider):
    models = SUPPORTED_MODELS

    def __init__(self, *, secret_minter: SecretMinter = mint_secret, **transport_options) -> None:
        super().__init__(**transport_options)
        self._secret_minter = secret_minter
        self._input_resampler: StreamingResampler | None = None
        self._output_resampler: StreamingResampler | None = None

    async def _initialize(self, config: ProviderConfig, tools: tuple[ToolSpec, ...]) -> None:
        session = self._session(config, tools)
        codec = config.options.get("elevenlabs_codec", "pcmu")
        if codec not in ("pcmu", "pcm24"):
            raise ProviderError("provider_configuration")
        input_format = output_format = PCMU
        if codec == "pcm24":
            input_format, output_format = _PCM24, _PCM_OUTPUT
            self._bytes_per_ms = 48
            self._input_resampler = StreamingResampler(8_000, 24_000)
            self._output_resampler = StreamingResampler(24_000, 8_000)
            session["audio"]["input"]["format"] = input_format
            session["audio"]["output"]["format"] = output_format
        if "temperature" in config.options:
            session["temperature"] = config.options["temperature"]
        session["model"] = config.model
        if "max_output_tokens" in session:
            session["max_response_output_tokens"] = session.pop("max_output_tokens")
        secret = await self._secret_minter(config.api_key, session)
        await self._connect("wss://api.elevenlabs.io/v1/convai/realtime", auth_header(secret))
        created = await self._expect("session.created")
        require_paired_format(created.get("session"), input_format, output_format)

    async def send_audio(self, pcmu: bytes) -> None:
        if self._input_resampler is None:
            await super().send_audio(pcmu)
            return
        if not isinstance(pcmu, bytes) or len(pcmu) > MAX_PCM_BYTES // 8:
            raise ProviderError("provider_protocol")
        pcm16 = self._input_resampler.process(pcmu_to_pcm16(pcmu))
        if pcm16:
            await self._send({"type": "input_audio_buffer.append", "audio": audio_text(pcm16)})

    def _decode_audio(self, data: bytes) -> bytes:
        if self._output_resampler is None:
            return data
        if len(data) % 2 or len(data) > MAX_PCM_BYTES:
            raise ProviderError("provider_protocol")
        return pcm16_to_pcmu(self._output_resampler.process(data))

    def _finish_audio(self, status: object) -> bytes:
        if self._output_resampler is None:
            return b""
        if status != "completed":
            self._output_resampler.reset()
            return b""
        return pcm16_to_pcmu(self._output_resampler.process(b"", last=True))

    async def interrupt(self, played_ms: int) -> None:
        if self._output_resampler is not None:
            self._output_resampler.reset()
        await super().interrupt(played_ms)

    async def farewell(self, text: str) -> bool:
        return False
