import base64
from pathlib import Path

import pytest

from voice_ai_lab.configuration import ProfileSelectionError, load_config, resolve_inputs, resolve_session_inputs
from voice_ai_lab.providers import create_provider


@pytest.fixture
def example(tmp_path):
    (tmp_path / "key").write_text("FixtureOnlyKey1234", encoding="ascii")
    (tmp_path / "secret").write_bytes(base64.b64encode(bytes(range(32))))
    source = (Path(__file__).parents[1] / "config/local.example.toml").read_text(encoding="utf-8")
    return tmp_path / "config.toml", source.replace("/run/secrets/genesys-api-key", "key").replace(
        "/run/secrets/genesys-signing-secret", "secret"
    )


def test_local_profile_and_exact_echo(example):
    path, source = example
    path.write_text(source, encoding="utf-8")
    runtime = load_config(path)
    assert runtime.mode == "local_fake" and runtime.probe_paths == ("/audiohook",)
    route, profile = next(iter(runtime.route_profiles.items()))
    assert profile.api_key == "" and route == "/audiohook/lab-openai"
    result = resolve_inputs(profile, {"AI_VENDOR": "openai", "AI_MODEL": "gpt-realtime-2.1", "LANGUAGE": "en-US"})
    assert result == profile
    assert "FixtureOnlyKey" not in repr(runtime)


@pytest.mark.parametrize("inputs", [
    {"AI_VENDOR": "grok"}, {"AI_MODEL": "random"}, {"AI_MAX_OUTPUT_TOKENS": "inf"},
    {"LANGUAGE": "zz-ZZ"}, {"CUSTOMER_DATA": "example"}, {"API_URL": "https://example.invalid"},
    {"DATA_ACTION_IDS": "example"}, {"MCP_TOOLS_JSON": "[]"}, {"AI_SYSTEM_PROMPT": "unexpected"},
])
def test_rejects_unapproved_overrides(example, inputs):
    path, source = example
    path.write_text(source, encoding="utf-8")
    profile = next(iter(load_config(path).route_profiles.values()))
    with pytest.raises(ValueError):
        resolve_inputs(profile, inputs)


@pytest.mark.parametrize("old,new", [
    ('"127.0.0.1:8080"', '"example.invalid"'), ('"/audiohook/lab-openai"', '"/audiohookish"'),
    ('usage = true', 'usage = true\nsummaries = true'), ('"marin"', '"unqualified_voice"'),
    ('30', '900'), ('usage = true', 'usage = true\nunknown = 1'),
])
def test_rejects_bad_config(example, old, new):
    path, source = example
    path.write_text(source.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_gpt_live_backend_requires_explicit_external_profile(example):
    path, source = example
    local = source.replace('gpt-realtime-2.1', 'gpt-live-1.1') + '\ngpt_live_backend_model = "gpt-6-luna"\n'
    path.write_text(local, encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)
    permitted = local.replace('local_fake', 'multi_provider').replace('call_controls = true', 'call_controls = false')
    permitted += 'api_key_file = "key"\ngpt_live_reasoning_effort = "low"\n'
    path.write_text(permitted, encoding="utf-8")
    assert next(iter(load_config(path).route_profiles.values())).options["gpt_live_backend_model"] == "gpt-6-luna"


def test_local_profile_rejects_web_search(example):
    path, source = example
    path.write_text(source + '\ngrok_web_search_domains = ["example.com"]\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(path)


def test_unified_switching_uses_only_configured_profile_and_credentials(example):
    path, _ = example
    source = (Path(__file__).parents[1] / "config/multi-provider.example.toml").read_text(encoding="utf-8")
    source = source.replace("REPLACE_WITH_APPROVED_DEV_UUID", "00000000-0000-4000-8000-000000000001")
    source = source.replace("/run/secrets/", "").replace('"genesys-api-key"', '"key"').replace('"genesys-signing-secret"', '"secret"')
    source += '''
[profiles.openai-mini]
vendor = "openai"
model = "gpt-realtime-2.1-mini"
voice = "coral"
api_key_file = "openai-api-key"
agent_name = "Fixture persona"
instructions = "Use the synthetic scenario."

[profiles.openai-mini.vad]
threshold = 0.6
'''
    path.write_text(source, encoding="utf-8")
    for name in ("openai", "elevenlabs"):
        (path.parent / f"{name}-api-key").write_text(f"fixture-{name}", encoding="ascii")
    settings = load_config(path)
    assert settings.unavailable_profiles == {"gpt-live", "gemini", "grok", "phonic"}
    default = next(iter(settings.route_profiles.values()))
    select = lambda args: resolve_session_inputs(settings, default, args)
    assert select({"AI_VENDOR": "openai", "LANGUAGE": "uk-UA"}).language == "uk-UA"
    assert select({"AI_VENDOR": "elevenlabs"}).api_key == "fixture-elevenlabs"
    chosen = select({"AI_MODEL": "gpt-realtime-2.1-mini", "AI_VOICE": "coral", "AGENT_NAME": "Fixture persona",
                     "AI_SYSTEM_PROMPT": "Use the synthetic scenario.", "AI_VAD_THRESHOLD": "0.6"})
    assert chosen.api_key == "fixture-openai" and chosen.options["vad"] == {"threshold": 0.6}
    assert type(create_provider(chosen.vendor, chosen.model, configured=True)).__name__ == "OpenAIRealtimeProvider"
    with pytest.raises(ProfileSelectionError, match="call_profile_unavailable"):
        select({"AI_PROFILE": "phonic"})
    for args in ({"AI_PROFILE": "elevenlabs", "AI_VOICE": "marin"}, {"AI_VENDOR": "openai", "API_URL": "https://bad.invalid"},
                 {"AI_PROFILE": "openai-mini", "AI_VAD_THRESHOLD": "0.8"}):
        with pytest.raises(ProfileSelectionError, match="call_profile_not_allowed"):
            select(args)
    assert "fixture-elevenlabs" not in repr(settings)

    (path.parent / "openai-api-key").unlink()
    settings = load_config(path)
    with pytest.raises(ProfileSelectionError, match="call_profile_unavailable"):
        select({})
    assert select({"AI_PROFILE": "elevenlabs"}).api_key == "fixture-elevenlabs"
