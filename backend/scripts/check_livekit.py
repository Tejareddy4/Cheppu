"""Opt-in live smoke test: synthetic greeting, audio receipt and controls; no user mic.

python scripts/check_livekit.py https://<app-host>
Omit the URL to test the worker configured in the current environment directly.
Uses a temporary session/room. Calls LiveKit and Gemini and may incur small usage.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from livekit import rtc


async def check(token):
    assert token and token.get("transport") == "livekit", "LiveKit voice is not ready"
    room, audio, tasks = rtc.Room(), asyncio.Event(), []

    async def read(track):
        stream = rtc.AudioStream(track)
        try:
            async for event in stream:
                if any(event.frame.data):
                    audio.set()
                    break
        finally:
            await stream.aclose()

    @room.on("track_subscribed")
    def subscribed(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            tasks.append(asyncio.create_task(read(track)))

    try:
        await room.connect(token["url"], token["token"])

        @room.local_participant.register_rpc_method("cheppu.tool")
        async def tool(data):
            return json.dumps({"say": "This is a temporary voice integration test."})

        agent = None
        for _ in range(300):
            agent = next((p for p in room.remote_participants.values()
                          if p.attributes.get("cheppu.voice") == "ready"), None)
            if agent:
                break
            await asyncio.sleep(0.1)
        assert agent, "Agent did not become ready"

        async def control(action, text=None):
            return await room.local_participant.perform_rpc(
                destination_identity=agent.identity, method="cheppu.control",
                payload=json.dumps({"action": action, "text": text}), response_timeout=10)

        await control("say", "This is a temporary voice integration test. The voice connection is ready.")
        await asyncio.wait_for(audio.wait(), 30)
        print("PASS: token dispatch, agent readiness, Gemini reply and non-silent WebRTC audio received")
        for action in ("interrupt", "pause", "resume", "hold", "resume"):
            assert await control(action) == "ok"
        print("PASS: interrupt, pause, resume and verification hold controls")
    finally:
        await room.disconnect()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with httpx.Client(base_url=sys.argv[1], timeout=30) as client:
            response = client.post("/api/session", json={"lang": "en-IN", "speak": False})
            response.raise_for_status()
            sid = response.json()["session_id"]
            try:
                response = client.post(f"/api/session/{sid}/live")
                response.raise_for_status()
                asyncio.run(check(response.json()))
            finally:
                client.delete(f"/api/session/{sid}").raise_for_status()
    else:
        from app.services.livekit_voice import connection
        asyncio.run(check(connection("en-IN")))
