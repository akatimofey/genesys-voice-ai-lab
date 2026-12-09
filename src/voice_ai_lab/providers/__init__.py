"""Provider selection for exact, server-configured model profiles."""

import re

from ..contracts import Provider, ProviderError


_MODEL_FAMILIES = {
    "openai": (("openai_realtime", r"gpt-realtime(?:-[a-zA-Z0-9._-]+)?"),
               ("gpt_live", r"gpt-live(?:-[a-zA-Z0-9._-]+)?")),
    "elevenlabs": (("elevenlabs", r"eleven_realtime(?:_[a-zA-Z0-9._-]+)?"),),
    "gemini": (("gemini", r"gemini-(?:[a-zA-Z0-9._]+-)*live(?:-[a-zA-Z0-9._-]+)?"),),
    "grok": (("grok", r"grok-voice(?:-[a-zA-Z0-9._-]+)?"),),
    "phonic": (("phonic", r"phonic-[a-zA-Z0-9._-]+"),),
}


def provider_family(vendor: str, model: str) -> str | None:
    if not isinstance(vendor, str) or not isinstance(model, str) or len(model) > 80:
        return None
    return next((family for family, pattern in _MODEL_FAMILIES.get(vendor, ())
                 if re.fullmatch(pattern, model)), None)


def create_provider(vendor: str, model: str, *, configured: bool = False) -> Provider:
    match provider_family(vendor, model):
        case "openai_realtime":
            from .openai_realtime import SUPPORTED_MODELS, OpenAIRealtimeProvider as Adapter
        case "gpt_live":
            from .gpt_live import SUPPORTED_MODELS, GPTLiveProvider as Adapter
        case "elevenlabs":
            from .elevenlabs import SUPPORTED_MODELS, ElevenLabsProvider as Adapter
        case "gemini":
            from .gemini import SUPPORTED_MODELS, GeminiLiveProvider as Adapter
        case "grok":
            from .grok import SUPPORTED_MODELS, GrokVoiceProvider as Adapter
        case "phonic":
            from .phonic import SUPPORTED_MODELS, PhonicProvider as Adapter
        case _:
            raise ProviderError("provider_configuration")
    if configured or model in SUPPORTED_MODELS:
        return Adapter()
    raise ProviderError("provider_configuration")
