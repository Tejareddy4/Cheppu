import logging
import os
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import config
from app.api import admin, agent, desk, letter, live, session, voice
from app.services import ai, auth, templates

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Cheppu")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(session.router)
app.include_router(live.router)
app.include_router(voice.router)
app.include_router(letter.router)
app.include_router(agent.router)
app.include_router(admin.router)
app.include_router(desk.router)
ai.load()  # admin model/key overrides from the DB
templates.load_all()  # admin-uploaded forms become voice request types
threading.Thread(target=auth.ensure_super_admin, daemon=True).start()


@app.get("/api/health")
def health():
    return {"ok": True, "mock": config.MOCK_MODE, "llm": config.USE_LLM, "provider": config.LLM_PROVIDER or None, "sarvam": config.USE_SARVAM and config.sarvam_ok,
            "db": "neon" if config.DATABASE_URL else "sqlite", "whatsapp": bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_ID), "phone_agent": bool(config.AGENT_TOKEN)}


# Serve the built frontend when present (docker image or after `npm run build`).
_dist = Path(os.getenv("FRONTEND_DIST", str(Path(__file__).resolve().parents[2] / "frontend" / "dist")))
if _dist.exists():
    from fastapi.responses import FileResponse

    @app.get("/admin", include_in_schema=False)
    def admin_page():
        return FileResponse(_dist / "index.html")

    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
