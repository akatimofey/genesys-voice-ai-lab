import base64
from pathlib import Path

import pytest

from voice_ai_lab.configuration import load_config, resolve_inputs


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
