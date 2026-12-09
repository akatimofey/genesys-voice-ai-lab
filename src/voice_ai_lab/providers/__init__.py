"""Provider selection for exact, server-configured model profiles."""

from ..contracts import Provider, ProviderError


def create_provider(vendor: str, model: str) -> Provider:
    if vendor == "openai":
        from .openai_realtime import SUPPORTED_MODELS, OpenAIRealtimeProvider

        if model in SUPPORTED_MODELS:
            return OpenAIRealtimeProvider()
        if model == "gpt-live-1.1":
            from .gpt_live import GPTLiveProvider

            return GPTLiveProvider()
    elif vendor == "elevenlabs":
        from .elevenlabs import SUPPORTED_MODELS, ElevenLabsProvider

        if model in SUPPORTED_MODELS:
            return ElevenLabsProvider()
    elif vendor == "gemini":
        from .gemini import SUPPORTED_MODELS, GeminiLiveProvider

        if model in SUPPORTED_MODELS:
            return GeminiLiveProvider()
    elif vendor == "grok":
        from .grok import SUPPORTED_MODELS, GrokVoiceProvider

        if model in SUPPORTED_MODELS:
            return GrokVoiceProvider()
    raise ProviderError("provider_configuration")
