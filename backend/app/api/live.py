import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException

from app import config
from app.api.session import load_conv
from app.services import ai, i18n

router = APIRouter(prefix="/api/session")
LIVE_LANGS = ["te-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN", "en-IN"]
WS_URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained"


@router.post("/{sid}/live")
def create_live(sid: str):
    conv = load_conv(sid)
    enabled = conv.lang in LIVE_LANGS
    if not config.GEMINI_API_KEY:
        raise HTTPException(503, "Gemini Live is unavailable: GEMINI_API_KEY is not configured")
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
    name = i18n.pack(conv.lang)["name_en"]
    words = i18n.pack(conv.lang)["words"]
    yes, no = " / ".join(words["yes"][:4]), " / ".join(words["no"][:3])
    # Without a hint Live transcribes short Telugu replies as Spanish ("అవును" -> "Aún no"); measured 2026-11-30.
    hint = ["en-IN"] if conv.lang == "en-IN" else [conv.lang, "en-IN"]  # English words are common inside Indian-language speech
    prompt = ("You are the voice of Cheppu, helping a rural citizen write an application letter.\n"
              "For every user utterance call cheppu_turn once with exactly what they said, in their language. Never answer on your own.\n"
              "You do not know the questions; only cheppu_turn knows them. After the user speaks you MUST call cheppu_turn before saying anything. Never ask a question yourself.\n"
              "Speak only the returned say text, word for word. Do not add questions, advice or small talk.\n"
              f"RESPOND IN {i18n.pack(conv.lang)['name_en']}. YOU MUST RESPOND UNMISTAKABLY IN {i18n.pack(conv.lang)['name_en']}.\n"
              "Keep silent until the user speaks after you finish.\n"
              f"Speak ONLY {name}. Never switch to another language, even if the user uses words from another language.\n"
              f"Use only the {name} script; never output Arabic, Urdu or other scripts unless the user's language uses them.\n"
              f"The user speaks {name}, often mixed with English or Hindi words. Very short replies are common and must be passed on exactly: "
              f"{yes} mean yes; {no} mean no. Never transcribe {name} as another language.\n"
              "When the app asks you to say a message, just say it; do not call cheppu_turn for it.\n"
              "In every cheppu_turn call, also set age_band from how the voice sounds: young (18-35), adult (36-59) or senior (60+).\n"
              "Each tool result has a pace instruction. Follow it exactly: older people need slower, clearer speech; never rush.\n"
              "If the user ASKS a question (which documents are needed, which office, fees, eligibility, rules, how long it takes) "
              "instead of answering, call cheppu_ask with the question, then speak its say text word for word.")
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
