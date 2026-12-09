import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import config
from app.api import agent, letter, live, session, voice

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Cheppu")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(session.router)
app.include_router(live.router)
app.include_router(voice.router)
app.include_router(letter.router)
app.include_router(agent.router)


@app.get("/api/health")
def health():
    return {"ok": True, "mock": config.MOCK_MODE, "llm": config.USE_LLM, "provider": config.LLM_PROVIDER or None, "sarvam": config.USE_SARVAM and config.sarvam_ok,
            "db": "neon" if config.DATABASE_URL else "sqlite", "whatsapp": bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_ID), "phone_agent": bool(config.AGENT_TOKEN)}


# Serve the built frontend when present (docker image or after `npm run build`).
_dist = Path(os.getenv("FRONTEND_DIST", str(Path(__file__).resolve().parents[2] / "frontend" / "dist")))
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
