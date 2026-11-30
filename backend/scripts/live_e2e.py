"""End-to-end voice test through Gemini Live, the way the browser does it.

Gemini Live speaks each test line (as a stand-in for a real user), the audio is streamed in as the
"microphone", Live calls cheppu_turn, and the backend's step/reply are printed with timings.

Run inside the app container (needs GEMINI_API_KEY):
    docker compose exec -T app python scripts/live_e2e.py te-IN "మా అమ్మకు పెన్షన్ రావడం లేదు" "అవును" "నా పేరు రాములు"
"""
import asyncio
import audioop
import base64
import json
import os
import sys
import time

import httpx
import websockets

API = os.getenv("CHEPPU_API", "http://localhost:8000/api/session")
WS = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key="
SILENCE = base64.b64encode(b"\0" * 3200).decode()  # 100 ms of 16 kHz PCM16
SAY = "Say exactly this text to the user, in the same language, with no additions, and do not call any tool: "


async def synth(text: str, lang_name: str) -> bytes:
    """Make a test utterance: Live speaks the text; return it as 16 kHz PCM16."""
    async with websockets.connect(WS + os.environ["GEMINI_API_KEY"], max_size=None) as ws:
        await ws.send(json.dumps({"setup": {"model": "models/gemini-3.8-live", "generationConfig": {"responseModalities": ["AUDIO"]},
                                            "systemInstruction": {"parts": [{"text": f"Repeat exactly what the user writes, in {lang_name}, nothing else."}]}}}))
        await ws.recv()
        await ws.send(json.dumps({"realtimeInput": {"text": text}}))
        pcm = b""
        while True:
            sc = json.loads(await ws.recv()).get("serverContent", {})
            for p in sc.get("modelTurn", {}).get("parts", []):
                if "inlineData" in p:
                    pcm += base64.b64decode(p["inlineData"]["data"])
            if sc.get("turnComplete"):
                return audioop.ratecv(pcm, 2, 1, 24000, 16000, None)[0]


async def main(lang: str, lines: list[str]) -> int:
    r = httpx.post(API, json={"lang": lang}, timeout=60).json()
    sid = r["session_id"]
    live = httpx.post(f"{API}/{sid}/live", timeout=30).json()
    lang_name = live["setup"]["setup"]["systemInstruction"]["parts"][0]["text"].split("RESPOND IN ")[1].split(".")[0]
    utters = [await synth(t, lang_name) for t in lines]
    failures = 0
    drifts = 0
    async with websockets.connect(live["ws_url"] + "?access_token=" + live["token"], max_size=None) as ws:
        await ws.send(json.dumps(live["setup"]))
        print("setup:", list(json.loads(await ws.recv()))[0])
        mic: dict = {"frames": []}

        async def stream_mic():
            while True:
                frame = mic["frames"].pop(0) if mic["frames"] else None
                data = base64.b64encode(frame).decode() if frame else SILENCE
                await ws.send(json.dumps({"realtimeInput": {"audio": {"data": data, "mimeType": "audio/pcm;rate=16000"}}}))
                await asyncio.sleep(0.1)

        task = asyncio.create_task(stream_mic())
        await ws.send(json.dumps({"realtimeInput": {"text": SAY + r["reply"]}}))

        async def turn(tag: str, user_spoke: bool, t0: float):
            nonlocal failures, drifts
            said, first, calls = "", None, 0
            user_text, drift, fallback_sent = "", False, False
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 60))
                sc = m.get("serverContent", {})
                said += sc.get("outputTranscription", {}).get("text", "")
                user_text += sc.get("inputTranscription", {}).get("text", "")
                audio_parts = [p for p in sc.get("modelTurn", {}).get("parts", []) if "inlineData" in p]
                if audio_parts and user_spoke and calls == 0 and not fallback_sent:
                    if not drift:
                        drift = True
                        drifts += 1
                        print("! drift: model answered without tool")
                    audio_parts = []
                if audio_parts and first is None:
                    first = time.time() - t0
                for call in m.get("toolCall", {}).get("functionCalls", []):
                    calls += 1
                    u = call["args"].get("utterance", "")
                    if not user_spoke:  # the app ignores tool calls before the user speaks
                        resp = {"say": ""}
                        print(f"  ! tool call before user spoke: {u!r}")
                    else:
                        tr = httpx.post(f"{API}/{sid}/text", json={"text": u, "speak": False}, timeout=120).json()
                        resp = {"say": tr["reply"], "step": tr["step"]}
                        print(f"  heard {u!r} -> {tr['step']}")
                    await ws.send(json.dumps({"toolResponse": {"functionResponses": [{"id": call["id"], "name": call["name"], "response": resp}]}}))
                if sc.get("turnComplete"):
                    if drift and not fallback_sent:
                        transcript = user_text.strip()
                        if transcript:
                            tr = httpx.post(f"{API}/{sid}/text", json={"text": transcript, "speak": False}, timeout=120).json()
                            calls += 1  # synthetic backend turn counts as this user's processed reply
                            print(f"  drift transcript {transcript!r} -> {tr['step']}")
                            await ws.send(json.dumps({"realtimeInput": {"text": SAY + tr["reply"]}}))
                            said = ""
                            fallback_sent = True
                            continue
                    elif said and (not user_spoke or calls or fallback_sent):
                        break
            if user_spoke and not calls:
                failures += 1
                print("  ! no tool call for this turn")
            print(f"[{tag}] reply audio after {first and round(first, 1)}s: {said[:90]}")

        await turn("greeting", False, time.time())
        for u, text in zip(utters, lines):
            mic["frames"] = [u[i:i + 3200] for i in range(0, len(u), 3200)]
            while mic["frames"]:
                await asyncio.sleep(0.05)
            await turn(text[:20], True, time.time())
        task.cancel()
    d = httpx.get(f"{API}/{sid}").json()
    print("final step:", d["step"], {f["key"]: f["value"] for f in d["fields"] if f["value"]})
    print("drift count:", drifts)
    return failures


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1], sys.argv[2:])))
