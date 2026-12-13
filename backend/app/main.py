import logging
import os
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import config
from app.api import admin, agent, avatar, callbacks, campaigns, desk, forms, letter, live, public, session, voice, whatsapp_chat, whatsapp_history
from app.services import admin_chat, ai, auth, evolution, form_agent, intents, notices, office, rag, service_forms, store, templates
from app.services import campaigns as campaign_jobs

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Cheppu")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(session.router)
app.include_router(live.router)
app.include_router(voice.router)
app.include_router(voice.form_voice)
app.include_router(letter.router)
app.include_router(letter.shared)
app.include_router(agent.router)
app.include_router(admin.router)
app.include_router(admin.public)
app.include_router(desk.router)
app.include_router(whatsapp_chat.router)
app.include_router(whatsapp_history.router)
app.include_router(campaigns.router)
app.include_router(callbacks.router)
ai.load()  # admin model/key overrides from the DB
office.load()  # WhatsApp server and help line from /admin Settings
service_forms.load_all()  # questions, offices and documents changed in /admin Services
try:
    store.fix_mobiles()
except Exception as e:  # DB down: tried again at the next start
    logging.getLogger("cheppu").warning("mobile clean-up skipped: %s", e)
templates.load_all()  # admin-uploaded forms become voice request types
notices.seed()
rag.sync_later()  # eligibility, checklists and notices answer free questions
admin_chat.sync_later()  # the admin chat assistant indexes the office's own records
app.include_router(forms.router)
app.include_router(public.router)  # public pages: services, meetings, notices, questions
threading.Thread(target=auth.ensure_super_admin, daemon=True).start()
if campaign_jobs.configured():
    campaign_jobs.start_worker()  # places queued campaign calls
intents.start_worker()  # people who could not apply before and can now: a draft campaign for the admin
app.include_router(avatar.router)
if config.FORMS_AUTOSCAN:
    threading.Thread(target=form_agent.scan_folder, daemon=True).start()  # index the services' PDF forms once per new PDF


@app.get("/api/health")
def health():
    return {"ok": True, "mock": config.MOCK_MODE, "llm": config.USE_LLM, "provider": config.LLM_PROVIDER or None,
            "sarvam": config.speech_available(), "speech": config.speech_available(),
            "speech_listen": config.speech_available(),
            "speech_speak": any(config.provider_ready("tts", p) for p in config.speech_order()),
            "db": "neon" if config.DATABASE_URL else "sqlite", "whatsapp": evolution.enabled() or bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_ID), "phone_agent": bool(config.AGENT_TOKEN)}


_warmed = [0.0]


@app.get("/api/warm")
def warm():
    """The page calls this on load, while the person reads the screen. It wakes a sleeping Render instance (this request
    itself), wakes Neon's suspended compute, and opens the connections to Gemini, Claude and Sarvam, so the first spoken
    turn does not pay for all three. Runs in the background and at most once a minute."""
    import time

    if time.time() - _warmed[0] < 60:
        return {"ok": True, "warm": "recent"}
    _warmed[0] = time.time()

    def go():
        from app.services import http

        try:
            store.ping()
        except Exception as e:
            logging.getLogger("cheppu").debug("warm db: %s", e)
        if config.MOCK_MODE:
            return
        # Listing models costs no quota and leaves a kept-alive connection behind.
        if config.GEMINI_API_KEY:
            try:
                http.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 1},
                         headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=10)
            except Exception as e:
                logging.getLogger("cheppu").debug("warm gemini: %s", e)
        if config.LLM_PROVIDER == "anthropic":  # Claude-backed: build the lazy client and open its connection now
            try:
                from app.services import llm

                llm._get_client().models.list(limit=1)
            except Exception as e:
                logging.getLogger("cheppu").debug("warm anthropic: %s", e)
        if config.SARVAM_API_KEY:
            try:
                http.get("https://api.sarvam.ai/", timeout=10)
            except Exception as e:
                logging.getLogger("cheppu").debug("warm sarvam: %s", e)
        if config.OPENAI_API_KEY:  # the last backup answers about twice as fast on an open connection
            try:
                http.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"}, timeout=10)
            except Exception as e:
                logging.getLogger("cheppu").debug("warm openai: %s", e)

    threading.Thread(target=go, daemon=True).start()
    return {"ok": True, "warm": "started"}


# Serve the built frontend when present (docker image or after `npm run build`).
_dist = Path(os.getenv("FRONTEND_DIST", str(Path(__file__).resolve().parents[2] / "frontend" / "dist")))
if _dist.exists():
    from starlette.exceptions import HTTPException as NotFound

    class Pages(StaticFiles):
        """Every page address (/services/pension_new, /admin/calls ...) is the same index.html; the router in the browser
        shows the page. Missing files and unknown /api paths stay 404."""

        async def get_response(self, path: str, scope):
            try:
                return await super().get_response(path, scope)
            except NotFound as e:
                page = path.replace("\\", "/")
                if e.status_code != 404 or page.split("/")[0] == "api" or "." in page.split("/")[-1]:
                    raise
                return await super().get_response("index.html", scope)

    app.mount("/", Pages(directory=_dist, html=True), name="frontend")
