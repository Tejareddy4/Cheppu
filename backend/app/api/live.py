import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException

from app import config
from app.api.session import load_conv
from app.services import ai
from app.services.voice_instructions import voice_instructions
from app.services.livekit_voice import connection, status

router = APIRouter(prefix="/api/session")
LIVE_LANGS = ["te-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN", "en-IN"]
WS_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained"


@router.post("/{sid}/live")
def create_live(sid: str):
    conv = load_conv(sid)
    enabled = conv.lang in LIVE_LANGS
    if not config.GEMINI_API_KEY:
        raise HTTPException(503, "Gemini Live is unavailable: GEMINI_API_KEY is not configured")
    if enabled and (livekit := connection(conv.lang)):
        return {**livekit, "enabled": True, "live_langs": LIVE_LANGS}
    expiry = (datetime.now(timezone.utc) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    try:
        response = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/auth_tokens",
            headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
            json={"uses": 5, "expireTime": expiry, "newSessionExpireTime": expiry}, timeout=10.0,
        )
        response.raise_for_status()
        token = response.json().get("name")
        if not token:
            raise ValueError("empty token response")
    except Exception as exc:
        ai.record("live", config.LIVE_MODEL, t0, False)
        raise HTTPException(503, "Gemini Live token minting failed") from exc
    ai.record("live", config.LIVE_MODEL, t0, True)  # one row per live voice session
    prompt, hint = voice_instructions(conv.lang)
    setup = {"setup": {
        "model": f"models/{config.LIVE_MODEL}",
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": config.GEMINI_VOICE}}}},
        "systemInstruction": {"parts": [{"text": prompt}]},
        "tools": [{"functionDeclarations": [
            {"name": "cheppu_turn", "description": "Process exactly one user utterance through the Cheppu application flow.", "behavior": "BLOCKING",
             "parameters": {"type": "OBJECT", "properties": {"utterance": {"type": "STRING"}, "age_band": {"type": "STRING", "enum": ["young", "adult", "senior"]}}, "required": ["utterance"]}},
            {"name": "cheppu_ask", "description": "Answer the user's question about required documents, offices, fees, eligibility or rules from official documents.", "behavior": "BLOCKING",
             "parameters": {"type": "OBJECT", "properties": {"question": {"type": "STRING"}}, "required": ["question"]}},
        ]}],
        "realtimeInputConfig": {"automaticActivityDetection": {"silenceDurationMs": config.LIVE_SILENCE_MS, "endOfSpeechSensitivity": "END_SENSITIVITY_LOW"}},
        "inputAudioTranscription": {"languageCodes": hint}, "outputAudioTranscription": {},
        "contextWindowCompression": {"slidingWindow": {}}, "sessionResumption": {},
    }}
    return {"token": token, "ws_url": WS_URL, "setup": setup, "live_langs": LIVE_LANGS, "enabled": enabled}


@router.get("/livekit/status")
def livekit_status():
    return status()
