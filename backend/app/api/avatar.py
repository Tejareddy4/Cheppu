"""Live video officer (LemonSlice, websocket-livekit transport).

Cheppu keeps doing STT, the LangGraph flow and TTS. LemonSlice only turns Cheppu's reply
audio into a half-body video of the officer (lips, eyes, head, hand gestures) and publishes
it into a LiveKit room that the browser watches. The browser streams the reply audio to
LemonSlice's WebSocket itself, so this module only creates the session and the tokens.
"""
import logging
import uuid

import httpx
from fastapi import APIRouter, HTTPException

from app import config

log = logging.getLogger("cheppu.avatar")
router = APIRouter(prefix="/api/avatar", tags=["avatar"])

LEMONSLICE_SESSIONS = "https://lemonslice.com/api/liveai/sessions"
SAMPLE_RATE = 24000  # Gemini Live already speaks 24 kHz PCM; TTS WAVs are resampled to this in the browser.
IDLE_TIMEOUT = 90    # seconds; idle time is billed, the browser restarts her on the next tap
OFFICER_PROMPT = ("a warm, patient Indian government officer speaking slowly to an elderly citizen, "
                  "nodding kindly and explaining with gentle open-hand gestures")
OFFICER_IDLE_PROMPT = "a calm, attentive officer listening with a soft smile"


def enabled() -> bool:
    return bool(config.LEMONSLICE_API_KEY and (config.LEMONSLICE_AGENT_ID or config.LEMONSLICE_IMAGE_URL)
                and config.LIVEKIT_URL and config.LIVEKIT_API_KEY and config.LIVEKIT_API_SECRET)


def _token(identity: str, room: str, publish: bool) -> str:
    from livekit import api

    grants = api.VideoGrants(room_join=True, room=room, can_publish=publish,
                             can_subscribe=not publish, can_publish_data=publish)
    return (api.AccessToken(config.LIVEKIT_API_KEY, config.LIVEKIT_API_SECRET)
            .with_identity(identity).with_name(identity).with_grants(grants).to_jwt())


def session_body(room: str) -> dict:
    body = {
        "transport_type": "websocket-livekit",
        "agent_prompt": OFFICER_PROMPT,
        "agent_idle_prompt": OFFICER_IDLE_PROMPT,
        "idle_timeout": IDLE_TIMEOUT,
        "audio_sample_rate": SAMPLE_RATE,
        "aspect_ratio": "2x3",  # half body, so her hands are in frame
        "livekit_properties": {
            "livekit_url": config.LIVEKIT_URL,
            "livekit_token": _token("officer", room, publish=True),
            "simulcast": True,
        },
    }
    if config.LEMONSLICE_AGENT_ID:
        body["agent_id"] = config.LEMONSLICE_AGENT_ID
    else:
        body["agent_image_url"] = config.LEMONSLICE_IMAGE_URL
    if config.LEMONSLICE_MODEL:
        body["model"] = config.LEMONSLICE_MODEL
    return body


@router.post("/session")
def create_session():
    if not enabled():
        return {"enabled": False}
    room = f"cheppu-{uuid.uuid4().hex[:12]}"
    try:
        r = httpx.post(LEMONSLICE_SESSIONS, headers={"X-API-Key": config.LEMONSLICE_API_KEY},
                       json=session_body(room), timeout=20)
        r.raise_for_status()
        data = r.json()
        ws = data["websocket_address"]
    except Exception as e:  # the browser keeps the SVG avatar
        log.warning("lemonslice session failed: %s", e)
        raise HTTPException(502, "avatar unavailable")
    return {
        "enabled": True,
        "livekit_url": config.LIVEKIT_URL,
        "viewer_token": _token(f"viewer-{uuid.uuid4().hex[:6]}", room, publish=False),
        "websocket_address": ws,
        "session_id": data.get("session_id"),
        "sample_rate": SAMPLE_RATE,
    }
