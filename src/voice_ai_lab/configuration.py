"""Load server-owned profiles and resolve allowlisted Architect selections."""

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
from .providers import provider_family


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
PROFILE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
VOICE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,47}\Z")
_PROVIDER_FIELDS = {
    "vendor", "model", "voice", "api_key_file", "language", "allowed_languages", "instructions",
    "agent_name", "company_name", "success_prompt", "escalation_prompt", "max_output_tokens", "turn_detection",
    "temperature", "grok_reasoning_effort", "grok_keyterms", "elevenlabs_codec", "summary_instructions",
    "gpt_live_backend_model", "gpt_live_reasoning_effort", "grok_web_search_domains", "gemini_resume",
    "phonic_agent", "phonic_turn_taking", "phonic_intelligence_level", "phonic_resume", "vad",
}
_TURN_MODES = {
    "openai_realtime": ("server_vad", "semantic_vad"), "elevenlabs": ("server_vad", "semantic_vad"),
    "gpt_live": ("native", "server_vad"), "gemini": ("native", "server_vad"),
    "grok": ("server_vad",), "phonic": ("native",),
}
_FAMILY_OPTIONS = {
    "openai_realtime": {"summary_instructions", "vad"},
    "elevenlabs": {"elevenlabs_codec", "temperature"},
    "gpt_live": {"gpt_live_backend_model", "gpt_live_reasoning_effort"},
    "gemini": {"temperature", "gemini_resume", "vad"},
    "grok": {"grok_reasoning_effort", "grok_keyterms", "grok_web_search_domains"},
    "phonic": {"phonic_agent", "phonic_turn_taking", "phonic_intelligence_level", "phonic_resume", "vad"},
}
_PROVIDER_OPTIONS = set().union(*_FAMILY_OPTIONS.values())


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
    profiles: dict[str, ProviderConfig] = field(default_factory=dict, repr=False)
    unavailable_profiles: frozenset[str] = frozenset()
    default_profile: str = ""
    debug: bool = False


class ProfileSelectionError(ValueError):
    """An Architect selection failure with a fixed, content-free reason."""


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
    return read_secret_file(base / filename)


def read_secret_file(path: Path) -> str:
    try:
        if not path.is_file() or path.stat().st_size > 4096:
            raise ValueError("invalid_secret_file")
        with path.open("rb") as stream:
            value = stream.read(4097).decode("ascii").strip()
    except (OSError, UnicodeError):
        raise ValueError("invalid_secret_file") from None
    if not value or len(value) > 4096 or any(not 33 <= ord(char) <= 126 for char in value):
        raise ValueError("invalid_secret_material")
    return value


def load_config(path: Path) -> RuntimeConfig:
    if path.stat().st_size > 65_536:
        raise ValueError("configuration_too_large")
    with path.open("rb") as stream:
        root = tomllib.load(stream)
    if root.keys() - {"deployment", "genesys", "provider", "profiles", "data_actions", "mcp"}:
        raise ValueError("unsupported_configuration_fields")
    deployment = _section(root, "deployment", {
        "mode", "call_controls", "summaries", "usage", "max_session_seconds", "default_profile", "debug",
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

    summaries = _flag(deployment, "summaries")
    tools = {name: root[name] for name in ("data_actions", "mcp") if name in root}
    if any(not isinstance(value, dict) for value in tools.values()):
        raise ValueError("invalid_tool_configuration")
    enabled_tools = any(_flag(value, "enabled") for value in tools.values())
    call_controls = _flag(deployment, "call_controls")
    profiles: dict[str, ProviderConfig] = {}
    unavailable = set()
    default_profile = _text(deployment, "default_profile", 32)
    if "profiles" in root:
        if "provider" in root or mode == "openai_dev":
            raise ValueError("conflicting_profile_configuration")
        raw = root["profiles"]
        if not isinstance(raw, dict) or not 1 <= len(raw) <= 24:
            raise ValueError("invalid_profiles")
        for name in raw:
            if not PROFILE_NAME.fullmatch(name):
                raise ValueError("invalid_profile_name")
            table = _section(raw, name, _PROVIDER_FIELDS | {"enabled", "tools", "call_controls"})
            if not _flag(table, "enabled", True):
                unavailable.add(name)
                continue
            profile = _load_provider(path.parent, table, mode, name)
            if provider_family(profile.vendor, profile.model) == "gpt_live" and not profile.options.get("gpt_live_backend_model"):
                if profile.options["tools"] or call_controls and profile.options["call_controls"]:
                    raise ValueError("gpt_live_tools_require_backend")
            profiles[name] = profile
            if mode != "local_fake" and not profile.api_key:
                unavailable.add(name)
        if default_profile not in profiles:
            raise ValueError("missing_default_profile")
        default = profiles[default_profile]
    else:
        if default_profile:
            raise ValueError("missing_profiles")
        default = _load_provider(path.parent, _section(root, "provider", _PROVIDER_FIELDS), mode)
    if mode in {"local_fake", "openai_dev"} and (summaries or enabled_tools):
        raise ValueError("baseline_profile_forbids_external_tools_or_summaries")
    return RuntimeConfig(
        mode, authority, org_id, api_key, secret, {route: default},
        ("/audiohook",) if _flag(ingress, "probe_on_base", True) else (),
        call_controls, summaries, _flag(deployment, "usage", True),
        _bounded_int(deployment, "max_session_seconds", 120, 10, 300), tools,
        profiles, frozenset(unavailable), default_profile, _flag(deployment, "debug"),
    )


def _load_provider(base: Path, provider: dict, mode: str, name: str = "") -> ProviderConfig:
    vendor = _text(provider, "vendor", 32)
    model = _text(provider, "model", 80)
    voice = _text(provider, "voice", 80)
    family = provider_family(vendor, model)
    if family is None or not (
        VOICE_NAME.fullmatch(voice) if name else voice in PROFILES.get((vendor, model), ())
    ):
        raise ValueError("provider_profile_not_allowed")
    if mode == "openai_dev" and (vendor, model) != ("openai", "gpt-realtime-2.1"):
        raise ValueError("openai_profile_required")
    if name and (provider.keys() & _PROVIDER_OPTIONS) - _FAMILY_OPTIONS[family]:
        raise ValueError("unsupported_provider_option")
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
                  "gpt_live_backend_model", "gpt_live_reasoning_effort", "phonic_agent", "phonic_turn_taking",
                  "phonic_intelligence_level")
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
    detection = _text(provider, "turn_detection", 16, _TURN_MODES[family][0] if name else "server_vad")
    if detection not in (_TURN_MODES[family] if name else {"server_vad", "semantic_vad", "native"}):
        raise ValueError("unsupported_turn_detection")
    options["turn_detection"] = detection
    if "vad" in provider:
        options["vad"], options["vad_echoes"] = _vad_options(family, detection, provider["vad"])
    for key in ("gemini_resume", "phonic_resume"):
        if key in provider:
            options[key] = _flag(provider, key)
    if family == "phonic":
        from .providers.phonic import AGENT_SLUG, TURN_TAKING

        if (not AGENT_SLUG.fullmatch(options.get("phonic_agent", ""))
            or options.get("phonic_turn_taking", "standard") not in TURN_TAKING
            or options.get("phonic_intelligence_level", "standard") not in {"standard", "high"}):
            raise ValueError("invalid_phonic_profile")
    if {"gpt_live_backend_model", "gpt_live_reasoning_effort"} & options.keys():
        if (mode != "multi_provider" and not (name and mode == "local_fake") or family != "gpt_live"
            or options.get("gpt_live_backend_model") != "gpt-6-luna"
            or options.get("gpt_live_reasoning_effort", "low") not in {"low", "none"}):
            raise ValueError("unsupported_gpt_live_backend_profile")
    if name:
        names = provider.get("tools", [])
        if (not isinstance(names, list) or len(names) > 24
            or any(not isinstance(item, str) or not TOOL_NAME.fullmatch(item) for item in names)
            or len(set(names)) != len(names)):
            raise ValueError("invalid_profile_tools")
        options.update(profile_name=name, tools=tuple(names), call_controls=_flag(provider, "call_controls", True))
        if "max_output_tokens" in provider and (family in {"grok", "phonic"} or (
            family == "gpt_live" and not options.get("gpt_live_backend_model")
        )):
            raise ValueError("unsupported_output_token_limit")
    token_limit = (_bounded_int(provider, "max_output_tokens", 512, 16, 4096)
                   if not name or "max_output_tokens" in provider else None)
    key = ""
    if mode != "local_fake":
        if name:
            _text(provider, "api_key_file", 1024)
            try:
                key = _read_secret(base, provider, "api_key_file")
            except ValueError:
                pass  # The explicitly selected profile is unavailable; other profiles remain usable.
        else:
            key = _read_secret(base, provider, "api_key_file")
    return ProviderConfig(vendor, model, voice, key, language, instructions, token_limit, detection, options)


def _vad_options(family: str, mode: str, settings: object) -> tuple[dict, dict]:
    time_values = {"prefix_padding_ms": 2000, "silence_duration_ms": 3000}
    field_names: dict[str, str] = {}
    choices: dict[str, tuple[str, ...]] = {}
    if family == "openai_realtime" and mode == "semantic_vad":
        choices = {"eagerness": ("auto", "low", "medium", "high")}
    elif family == "openai_realtime":
        field_names = {key: key for key in (*time_values, "threshold")}
    elif family == "gemini":
        field_names = {"prefix_padding_ms": "prefixPaddingMs", "silence_duration_ms": "silenceDurationMs",
                       "start_sensitivity": "startOfSpeechSensitivity", "end_sensitivity": "endOfSpeechSensitivity"}
        choices = {"start_sensitivity": ("low", "high"), "end_sensitivity": ("low", "high")}
    elif family == "phonic":
        time_values = {"prefix_padding_ms": 2000, "silence_duration_ms": 1500, "minimum_speech_ms": 1500}
        field_names = {"prefix_padding_ms": "vad_prebuffer_duration_ms", "silence_duration_ms": "vad_min_silence_duration_ms",
                       "minimum_speech_ms": "vad_min_speech_duration_ms", "threshold": "vad_threshold"}
    if not isinstance(settings, dict) or settings.keys() - field_names.keys() - choices.keys():
        raise ValueError("unsupported_vad_option")
    wire = {}
    for key, value in settings.items():
        if key in choices:
            if value not in choices[key]:
                raise ValueError("invalid_vad_option")
            if family == "gemini":
                edge = "START" if key == "start_sensitivity" else "END"
                value = f"{edge}_SENSITIVITY_{value.upper()}"
        elif key == "threshold":
            if type(value) not in (int, float) or not 0 <= value <= 1:
                raise ValueError("invalid_vad_option")
        elif type(value) is not int or not 0 <= value <= time_values[key]:
            raise ValueError("invalid_vad_option")
        wire[field_names.get(key, key)] = value
    return wire, {f"AI_VAD_{key.upper()}": value for key, value in settings.items()}


_TEXT_ECHOES = {
    "AI_SYSTEM_PROMPT": "system_prompt", "OPENAI_SYSTEM_PROMPT": "system_prompt",
    "AGENT_NAME": "agent_name", "COMPANY_NAME": "company_name",
    "SUCCESS_PROMPT": "success_prompt", "ESCALATION_PROMPT": "escalation_prompt",
    "GROK_REASONING_EFFORT": "grok_reasoning_effort", "GROK_KEYTERMS": "grok_keyterms",
    "AI_TEMPERATURE": "temperature", "OPENAI_TEMPERATURE": "temperature",
    "AI_TURN_DETECTION": "turn_detection",
}

_SELECTORS = {"AI_VENDOR", "AI_MODEL", "AI_VOICE"} | {
    f"{vendor}_{field}" for vendor in ("OPENAI", "ELEVENLABS", "GEMINI", "GROK", "PHONIC") for field in ("MODEL", "VOICE")
}


def resolve_inputs(profile: ProviderConfig, inputs: dict[str, str]) -> ProviderConfig:
    """Match configured selectors, choose an allowed locale, and validate optional echoes."""
    if len(inputs) > 24 or any(not isinstance(val, str) or len(val) > 2048 for val in inputs.values()):
        raise ValueError("invalid_session_parameters")
    aliases = {
        "AI_VENDOR": profile.vendor, "AI_MODEL": profile.model, "AI_VOICE": profile.voice,
        "AI_MAX_OUTPUT_TOKENS": profile.max_output_tokens, "OPENAI_MAX_OUTPUT_TOKENS": profile.max_output_tokens,
        f"{profile.vendor.upper()}_MODEL": profile.model, f"{profile.vendor.upper()}_VOICE": profile.voice,
    }
    aliases.update({key: profile.options.get(option) for key, option in _TEXT_ECHOES.items()})
    aliases.update(profile.options.get("vad_echoes", {}))
    language = inputs.get("LANGUAGE", profile.language)
    if language not in profile.options.get("allowed_languages", (profile.language,)):
        raise ValueError("language_not_allowed")
    for name, value in inputs.items():
        if name == "LANGUAGE":
            continue
        if aliases.get(name) is None or value != str(aliases[name]):
            raise ValueError("session_parameter_not_allowed")
    return replace(profile, language=language)


def resolve_session_inputs(settings: RuntimeConfig, default: ProviderConfig, inputs: dict[str, str]) -> ProviderConfig:
    if not settings.profiles:
        return resolve_inputs(default, inputs)
    name = inputs.get("AI_PROFILE")
    if name is not None:
        if name in settings.unavailable_profiles:
            raise ProfileSelectionError("call_profile_unavailable")
        if name not in settings.profiles:
            raise ProfileSelectionError("call_profile_not_allowed")
        try:
            return resolve_inputs(settings.profiles[name], {key: value for key, value in inputs.items() if key != "AI_PROFILE"})
        except ValueError:
            raise ProfileSelectionError("call_profile_not_allowed") from None

    if not _SELECTORS.intersection(inputs):
        if settings.default_profile in settings.unavailable_profiles:
            raise ProfileSelectionError("call_profile_unavailable")
        return resolve_inputs(default, inputs)

    matches = {}
    for key, profile in settings.profiles.items():
        try:
            matches[key] = resolve_inputs(profile, inputs)
        except ValueError:
            continue
    if settings.default_profile in matches:
        name = settings.default_profile
    elif len(matches) == 1:
        name = next(iter(matches))
    elif matches:
        raise ProfileSelectionError("call_profile_ambiguous")
    else:
        raise ProfileSelectionError("call_profile_not_allowed")
    if name in settings.unavailable_profiles:
        raise ProfileSelectionError("call_profile_unavailable")
    return matches[name]
