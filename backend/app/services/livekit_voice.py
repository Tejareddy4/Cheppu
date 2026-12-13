"""Short-lived, single-room voice credentials; never expose provider secrets."""
import json
import uuid
from datetime import timedelta

import httpx
from livekit import api

from app import config


def configured() -> bool:
    return bool(config.LIVEKIT_VOICE_ENABLED and config.LIVEKIT_URL
                and config.LIVEKIT_API_KEY and config.LIVEKIT_API_SECRET and config.GEMINI_API_KEY)


def status() -> dict:
    ready = False
    if configured():
        try:
            ready = httpx.get(config.LIVEKIT_VOICE_HEALTH_URL, timeout=1.0).status_code == 200
        except httpx.HTTPError:
            pass
    return {"configured": configured(), "ready": ready, "transport": "livekit" if ready else "gemini"}


def connection(lang: str) -> dict | None:
    if not status()["ready"]:
        return None
    room = f"cheppu-voice-{uuid.uuid4().hex}"
    identity = f"citizen-{uuid.uuid4().hex}"
    metadata = json.dumps({"identity": identity, "lang": lang})
    token = (api.AccessToken(config.LIVEKIT_API_KEY, config.LIVEKIT_API_SECRET)
             .with_identity(identity).with_ttl(timedelta(minutes=5))
             .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True,
                                         can_publish_sources=["microphone"], can_subscribe=True,
                                         can_publish_data=True, can_update_own_metadata=False))
             .with_room_config(api.RoomConfiguration(
                 empty_timeout=60, departure_timeout=20, max_participants=2,
                 agents=[api.RoomAgentDispatch(agent_name=config.LIVEKIT_VOICE_AGENT, metadata=metadata)]))
             .to_jwt())
    return {"transport": "livekit", "url": config.LIVEKIT_URL, "token": token, "room": room,
            "agent_name": config.LIVEKIT_VOICE_AGENT}
