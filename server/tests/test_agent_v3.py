"""v3 request shape: build the real agora-agents v3 body for the configured agent (no cloud).

`build_body` is the SDK function that turns the Agent into the Platform API `agent` object, so
these tests catch fields that v3 renamed or removed before a live session would reject them.
"""
import asyncio
import os
import sys

import pytest

from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.v3 import build_body


def _fresh_agent_module():
    sys.modules.pop("agent", None)
    import agent

    return agent


@pytest.fixture
def started(fake_env, monkeypatch):
    """Start the recipe agent with a fake session; return (v3 body, session kwargs)."""
    agent = _fresh_agent_module()
    captured = {}

    class FakeSession:
        async def start(self):
            return "v3-session-id"

        async def stop(self):
            pass

    def fake_create_async_session(self, **kwargs):
        captured["body"] = build_body(self)
        captured["kwargs"] = kwargs
        return FakeSession()

    monkeypatch.setattr(AgoraAgent, "create_async_session", fake_create_async_session)
    instance = agent.Agent()
    result = asyncio.run(instance.start(channel_name="ch", agent_uid=111, user_uid=222))
    assert result["agent_id"] == "v3-session-id"
    return captured["body"], captured["kwargs"]


def test_custom_llm_is_v3_byok_openai_style(started):
    body, _ = started
    llm = body["pipeline"]["llm"]
    assert llm["vendor"] == "custom"
    assert llm["style"] == "openai"
    assert llm["url"] == os.environ["CUSTOM_LLM_URL"]
    assert llm["credential"] == {
        "mode": "byok",
        "fields": {"api_key": os.environ["CUSTOM_LLM_API_KEY"]},
    }
    assert llm["model"] == os.environ["CUSTOM_LLM_MODEL"]
    assert llm["failure_message"]
    assert llm["max_history"] > 0
    assert "greeting_message" not in llm
    # Prod validates temperature and top_p in steps of 0.1.
    for name in ("temperature", "top_p"):
        value = (llm.get("params") or {}).get(name)
        if value is not None:
            assert abs(value * 10 - round(value * 10)) < 1e-9, f"{name}={value}"


def test_agent_fields_and_pipeline_are_v3(started):
    body, _ = started
    assert body["instructions"]
    assert "<" not in body["instructions"] and ">" not in body["instructions"]
    assert body["greeting"]["mode"] == "text" and body["greeting"]["text"]
    pipeline = body["pipeline"]
    assert pipeline["mode"] == "cascaded"
    assert pipeline["asr"]["vendor"] == "deepgram"
    assert pipeline["tts"]["vendor"] == "minimax"
    assert pipeline["tts"]["params"]["model"] == "speech-2.6-turbo"
    assert pipeline["tts"]["params"]["voice_setting"]["voice_id"]
    td = pipeline["turn_detection"]
    assert td["speech_threshold"] == 0.5
    assert td["start_of_speech"]["type"] == "vad"
    assert td["end_of_speech"] == {"type": "vad", "silence_duration_ms": 480}
    for removed in ("advanced_features", "parameters", "llm"):
        assert removed not in body


def test_session_arguments_are_v3(started):
    _, kwargs = started
    assert kwargs["channel"] == "ch"
    assert kwargs["agent_uid"] == "111"
    assert kwargs["remote_uids"] == ["222"]
    assert kwargs["max_duration"] == 3600
    assert kwargs["audio_scenario"] == "chorus"
    assert "expires_in" not in kwargs
    assert "enable_string_uid" not in kwargs


@pytest.mark.parametrize(
    "channel,agent_uid,user_uid",
    [("c" * 65, 1, 2), ("ch", 2147483648, 2), ("ch", 1, 2147483648)],
)
def test_start_rejects_values_over_v3_limits(fake_env, monkeypatch, channel, agent_uid, user_uid):
    agent = _fresh_agent_module()
    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: None)
    instance = agent.Agent()
    with pytest.raises(ValueError):
        asyncio.run(instance.start(channel_name=channel, agent_uid=agent_uid, user_uid=user_uid))


def test_client_uses_v3_platform_without_region(fake_env):
    agent = _fresh_agent_module()
    instance = agent.Agent()
    from agora_agent import AsyncAgora

    assert isinstance(instance.client, AsyncAgora)
    assert instance.client.app_id == os.environ["AGORA_APP_ID"]
