import asyncio
import json
from types import SimpleNamespace

import pytest

from voice_agent import CitizenVoice
from livekit.agents.llm import ToolError


def test_worker_routes_tools_to_bound_citizen_only():
    calls = []
    async def rpc(**kwargs):
        calls.append(kwargs)
        return '{"say":"Which village?","pace":"Speak slowly."}'
    room = SimpleNamespace(local_participant=SimpleNamespace(perform_rpc=rpc))
    agent = CitizenVoice(room, "citizen-bound", "te-IN")
    result = asyncio.run(agent.request("cheppu_turn", {"utterance": "Lakshmi"}))
    assert result["say"] == "Which village?"
    assert calls[0]["destination_identity"] == "citizen-bound"
    body = json.loads(calls[0]["payload"])
    assert body["name"] == "cheppu_turn" and body["args"] == {"utterance": "Lakshmi"}
    assert body["id"]
    agent.paused = True
    assert asyncio.run(agent.request("cheppu_turn", {"utterance": "ignored"})) == {"say": ""}
    assert len(calls) == 1


def test_interrupted_tool_cancels_only_its_browser_request():
    payloads, messages = [], []
    async def rpc(**kwargs):
        payloads.append(json.loads(kwargs["payload"]))
        raise asyncio.CancelledError()
    async def publish(data, **kwargs):
        messages.append((json.loads(data), kwargs))
    agent = CitizenVoice(SimpleNamespace(local_participant=SimpleNamespace(
        perform_rpc=rpc, publish_data=publish)), "citizen-bound", "en-IN")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.request("cheppu_ask", {"question": "Documents?"}))
    assert messages[0][0] == {"action": "cancel", "id": payloads[0]["id"]}
    assert messages[0][1]["destination_identities"] == ["citizen-bound"]


def test_worker_failure_does_not_return_a_made_up_form_result():
    async def rpc(**kwargs):
        raise RuntimeError("unavailable")
    agent = CitizenVoice(SimpleNamespace(local_participant=SimpleNamespace(perform_rpc=rpc)), "citizen-bound", "en-IN")
    with pytest.raises(ToolError, match="could not finish"):
        asyncio.run(agent.request("cheppu_turn", {"utterance": "yes"}))
