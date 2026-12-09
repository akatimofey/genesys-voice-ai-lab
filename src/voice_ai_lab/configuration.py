"""Load a fixed deployment policy and narrowly resolve Architect inputs."""

from __future__ import annotations

import base64
import binascii
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID

from .contracts import ProviderConfig, ProviderError


PROFILES = {
    ("openai", "gpt-realtime-2.1"): ("marin", "coral"),
    ("openai", "gpt-live-1.1"): ("marin", "coral"),
    ("elevenlabs", "eleven_realtime_v1_mini"): ("brian",),
    ("gemini", "gemini-4-live"): ("Kore",),
    ("grok", "grok-voice-3.0"): ("eve",),
}
AUTHORITY = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::[0-9]{1,5})?\Z")
LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}\Z")
ROUTE = re.compile(r"/audiohook/[a-z][a-z0-9-]{0,31}\Z")
API_KEY = re.compile(r"[A-Za-z0-9+/_-]{16,256}={0,2}\Z")


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    mode: str
    authority: str
    organization_id: str
    api_key: str = field(repr=False)
    signing_secret: bytes = field(repr=False)
    route_profiles: dict[str, ProviderConfig] = field(repr=False)
    probe_paths: tuple[str, ...]
    allow_call_controls: bool
    summaries_enabled: bool
    usage_enabled: bool
    max_session_seconds: int
    tools: dict[str, Any] = field(repr=False)


def _section(table: dict, key: str, keys: set[str]) -> dict:
    result = table.get(key, {})
    if not isinstance(result, dict) or result.keys() - keys:
        raise ValueError("unsupported_configuration_fields")
    return result


def _text(table: dict, key: str, maximum: int, default: str = "") -> str:
    value = table.get(key, default)
    if not isinstance(value, str) or len(value) > maximum or "\0" in value:
        raise ValueError("invalid_configuration_text")
    return value


def _flag(table: dict, key: str, default: bool = False) -> bool:
    value = table.get(key, default)
    if type(value) is not bool:
        raise ValueError("invalid_configuration_boolean")
    return value


def _bounded_int(table: dict, key: str, default: int, low: int, high: int) -> int:
    value = table.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid_configuration_integer")
    return value


def _read_secret(base: Path, table: dict, key: str) -> str:
    filename = _text(table, key, 1024)
    if not filename:
        raise ValueError("missing_secret_file")
    path = base / filename
    if not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("invalid_secret_file")
    with path.open("rb") as stream:
        value = stream.read(4097).decode("ascii").strip()
    if not value or len(value) > 4096 or any(not 33 <= ord(char) <= 126 for char in value):
        raise ValueError("invalid_secret_material")
    return value


def load_config(path: Path) -> RuntimeConfig:
    if path.stat().st_size > 65_536:
        raise ValueError("configuration_too_large")
    with path.open("rb") as stream:
        root = tomllib.load(stream)
    if root.keys() - {"deployment", "genesys", "provider", "data_actions", "mcp"}:
        raise ValueError("unsupported_configuration_fields")
    deployment = _section(root, "deployment", {
        "mode", "call_controls", "summaries", "usage", "max_session_seconds",
    })
    mode = _text(deployment, "mode", 32)
    if mode not in {"local_fake", "openai_dev", "multi_provider"}:
        raise ValueError("invalid_deployment_mode")
    ingress = _section(root, "genesys", {
        "authority", "organization_id", "api_key_file", "signing_secret_file", "route", "probe_on_base",
    })
    authority = _text(ingress, "authority", 260)
    route = _text(ingress, "route", 64)
    if not AUTHORITY.fullmatch(authority) or not ROUTE.fullmatch(route):
        raise ValueError("invalid_authority_or_route")
    if mode == "local_fake" and authority.split(":")[0] not in {"127.0.0.1", "localhost"}:
        raise ValueError("local_fake_requires_loopback_authority")
    org_id = _text(ingress, "organization_id", 36)
    if str(UUID(org_id)) != org_id or UUID(org_id).int == 0:
        raise ValueError("invalid_organization_id")
    api_key = _read_secret(path.parent, ingress, "api_key_file")
    if not API_KEY.fullmatch(api_key):
        raise ValueError("invalid_api_key")
    encoded = _read_secret(path.parent, ingress, "signing_secret_file")
    try:
        secret = base64.b64decode(encoded + "=" * (-len(encoded) % 4), validate=True)
    except binascii.Error:
        raise ValueError("invalid_signing_secret") from None
    if not 32 <= len(secret) <= 64:
        raise ValueError("invalid_signing_secret_length")

    provider = _section(root, "provider", {
        "vendor", "model", "voice", "api_key_file", "language", "allowed_languages", "instructions",
        "agent_name", "company_name", "success_prompt", "escalation_prompt", "max_output_tokens", "turn_detection",
        "temperature", "grok_reasoning_effort", "grok_keyterms", "elevenlabs_codec", "summary_instructions",
        "gpt_live_backend_model", "gpt_live_reasoning_effort",
        "grok_web_search_domains",
    })
    vendor = _text(provider, "vendor", 32)
    model = _text(provider, "model", 80)
    voice = _text(provider, "voice", 80)
    if voice not in PROFILES.get((vendor, model), ()):
        raise ValueError("provider_profile_not_allowed")
    if mode == "openai_dev" and (vendor, model) != ("openai", "gpt-realtime-2.1"):
        raise ValueError("openai_profile_required")
    language = _text(provider, "language", 24, "en-US")
    languages = provider.get("allowed_languages", [language])
    if (not isinstance(languages, list) or not 1 <= len(languages) <= 8
        or any(not isinstance(item, str) or not LOCALE.fullmatch(item) for item in languages)
        or language not in languages):
        raise ValueError("invalid_languages")
    instructions = _text(provider, "instructions", 2048,
                         "Use a short response for this synthetic lab. Use only configured tools.")
    options: dict[str, Any] = {"allowed_languages": tuple(languages), "system_prompt": instructions}
    extra_text = ("agent_name", "company_name", "success_prompt", "escalation_prompt",
                  "grok_reasoning_effort", "grok_keyterms", "elevenlabs_codec", "summary_instructions",
                  "gpt_live_backend_model", "gpt_live_reasoning_effort")
    for key in extra_text:
        if key in provider:
            options[key] = _text(provider, key, 256)
    if "grok_web_search_domains" in provider:
        if mode != "multi_provider" or vendor != "grok":
            raise ValueError("unsupported_web_search_profile")
        from .providers.grok import validate_web_search_domains

        try:
            options["grok_web_search_domains"] = validate_web_search_domains(provider["grok_web_search_domains"])
        except ProviderError:
            raise ValueError("unsupported_web_search_domains") from None
    if "temperature" in provider:
        temperature = provider["temperature"]
        if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
            raise ValueError("invalid_temperature")
        options["temperature"] = temperature
    detection = _text(provider, "turn_detection", 16, "server_vad")
    if detection not in {"server_vad", "semantic_vad", "native"}:
        raise ValueError("unsupported_turn_detection")
    profile = ProviderConfig(
        vendor, model, voice,
        "" if mode == "local_fake" else _read_secret(path.parent, provider, "api_key_file"),
        language, instructions, _bounded_int(provider, "max_output_tokens", 512, 16, 4096), detection, options,
    )
    summaries = _flag(deployment, "summaries")
    tools = {name: root[name] for name in ("data_actions", "mcp") if name in root}
    if any(not isinstance(value, dict) for value in tools.values()):
        raise ValueError("invalid_tool_configuration")
    enabled_tools = any(_flag(value, "enabled") for value in tools.values())
    call_controls = _flag(deployment, "call_controls")
    if {"gpt_live_backend_model", "gpt_live_reasoning_effort"} & options.keys():
        if (mode != "multi_provider" or (vendor, model) != ("openai", "gpt-live-1.1")
            or options.get("gpt_live_backend_model") != "gpt-6-luna" or enabled_tools or call_controls or summaries
            or options.get("gpt_live_reasoning_effort", "low") not in {"low", "none"}):
            raise ValueError("unsupported_gpt_live_backend_profile")
    if mode in {"local_fake", "openai_dev"} and (summaries or enabled_tools):
        raise ValueError("baseline_profile_forbids_external_tools_or_summaries")
    return RuntimeConfig(
        mode, authority, org_id, api_key, secret, {route: profile},
        ("/audiohook",) if _flag(ingress, "probe_on_base", True) else (),
        call_controls, summaries, _flag(deployment, "usage", True),
        _bounded_int(deployment, "max_session_seconds", 120, 10, 300), tools,
    )


_TEXT_ECHOES = {
    "AI_SYSTEM_PROMPT": "system_prompt", "OPENAI_SYSTEM_PROMPT": "system_prompt",
    "AGENT_NAME": "agent_name", "COMPANY_NAME": "company_name",
    "SUCCESS_PROMPT": "success_prompt", "ESCALATION_PROMPT": "escalation_prompt",
    "GROK_REASONING_EFFORT": "grok_reasoning_effort", "GROK_KEYTERMS": "grok_keyterms",
    "AI_TEMPERATURE": "temperature", "OPENAI_TEMPERATURE": "temperature",
}


def resolve_inputs(profile: ProviderConfig, inputs: dict[str, str]) -> ProviderConfig:
    """Architect may select an allowed locale and echo fixed deployment options."""
    if len(inputs) > 24 or any(not isinstance(val, str) or len(val) > 2048 for val in inputs.values()):
        raise ValueError("invalid_session_parameters")
    aliases = {
        "AI_VENDOR": profile.vendor, "AI_MODEL": profile.model, "AI_VOICE": profile.voice,
        "AI_MAX_OUTPUT_TOKENS": profile.max_output_tokens, "OPENAI_MAX_OUTPUT_TOKENS": profile.max_output_tokens,
        f"{profile.vendor.upper()}_MODEL": profile.model, f"{profile.vendor.upper()}_VOICE": profile.voice,
    }
    aliases.update({key: profile.options.get(option) for key, option in _TEXT_ECHOES.items()})
    language = inputs.get("LANGUAGE", profile.language)
    if language not in profile.options.get("allowed_languages", (profile.language,)):
        raise ValueError("language_not_allowed")
    for name, value in inputs.items():
        if name == "LANGUAGE":
            continue
        if aliases.get(name) is None or value != str(aliases[name]):
            raise ValueError("session_parameter_not_allowed")
    return replace(profile, language=language)
