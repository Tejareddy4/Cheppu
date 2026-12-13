"""Loopback-only, disposable walkthrough server. Never loads production credentials or records."""
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
# Prevent dotenv from restoring any credential or external service from the developer's environment.
for key in ("DATABASE_URL DATA_KEY GEMINI_API_KEY ANTHROPIC_API_KEY SARVAM_API_KEY OPENAI_API_KEY "
            "WHATSAPP_TOKEN WHATSAPP_PHONE_ID WHATSAPP_OFFICE_TO EVOLUTION_API_URL EVOLUTION_API_KEY "
            "WHATSAPP_WEBHOOK_URL WHATSAPP_WEBHOOK_SECRET SUPER_ADMIN_EMAIL SUPER_ADMIN_PASSWORD "
            "SARVAM_AGENT_API_KEY SARVAM_ORG_ID SARVAM_WORKSPACE_ID SARVAM_OUTBOUND_APP_ID "
            "SARVAM_OUTBOUND_CONNECTION_ID SARVAM_OUTBOUND_FROM LIVE_AGENT_NUMBER LEMONSLICE_API_KEY "
            "LEMONSLICE_AGENT_ID LIVEKIT_URL LIVEKIT_API_KEY LIVEKIT_API_SECRET").split():
    os.environ[key] = ""
runtime = Path(tempfile.mkdtemp(prefix="cheppu-flow-review-"))
os.environ.update(MOCK_MODE="true", FORMS_AUTOSCAN="false", LIVEKIT_VOICE_ENABLED="false", VERIFY_DOCS="true",
                  NEON_AUTH_URL="https://auth.example.test/auth", ADMIN_EMAILS="reviewer@example.test", AGENT_TOKEN="review-local",
                  DB_PATH=str(runtime / "review.sqlite3"), PDF_DIR=str(runtime / "letters"),
                  FRONTEND_DIST=str(ROOT / "frontend/dist"), APP_URL="http://127.0.0.1:8765")

from fastapi import Header, HTTPException
from app.main import app
from app.services import auth, cases, quality, store, templates


def local_admin(authorization: str | None = Header(default=None)):
    if authorization != "Bearer review-local":
        raise HTTPException(401, "Local review sign-in required")
    return {"email": "reviewer@example.test", "name": "Demo reviewer", "emailVerified": True}


app.dependency_overrides[auth.require_admin] = local_admin
store.save_meeting("DEMO: Village water review", "Synthetic walkthrough meeting; not a real office event.", "2027-01-12", "10:30",
                   [{"name": "Water supply", "description": "Review demo repair requests and residents' questions."}], mid="demo-meeting")
store.save_notice({"title": "DEMO: Bring your reference number", "body": "Synthetic notice for this walkthrough only. Bring your Cheppu reference when checking a request.",
                   "kind": "notification", "date": "2026-12-13", "source_url": "https://example.gov.in/demo", "active": True}, nid="demo-notice")
fields = {"applicant_name": "Demo Lakshmi", "village": "Demo Village", "mandal": "Demo Mandal", "district": "Demo District",
          "description": "DEMO: Water pipe leaks near the village school", "location_detail": "Near the demo school", "mobile": "9000000001"}
key = "walkthrough-water:water_or_streetlight_complaint"
store.add_submission(key, "en-IN", "water_or_streetlight_complaint", "9000000001", fields, {"subject": "Demo water repair request", "body": fields["description"]}, "Demo office", "web")
cases.open_case(key, "water_or_streetlight_complaint", fields, "web")
store.save_member("9000000001", None, "Demo Lakshmi", {"village": "Demo Village", "mandal": "Demo Mandal"})
store.save_conversation("demo-phone", "phone", "en-IN", None, [{"who": "citizen", "text": "Where can I check my request?"}, {"who": "assistant", "text": "Use your reference and mobile number on Track a request."}])
with quality.capture("What time does the demo office close?", "en-IN", conversation_id="demo-quality"):
    quality.mark(answer="I do not have that information. Please ask at the office.", outcome="missing")

# A plain synthetic PDF lets the real form-fill/download path run without a model or personal documents.
import fitz
pdf = fitz.open()
page = pdf.new_page()
page.insert_text((50, 50), "DEMO FORM - NOT AN OFFICIAL GOVERNMENT FORM", fontsize=13)
page.insert_text((50, 100), "Applicant name:")
page.insert_text((50, 160), "Request details:")
data = {"title": "DEMO: General request form", "office": "Demo office", "description": "Synthetic form for walkthrough testing only.", "service": "", "documents": [], "form_lang": "en-IN", "i18n": {},
        "fields": [{"key": "name", "kind": "text", "label_en": "Applicant name", "question_en": "What is your name?", "personal": False, "page": 0, "box": [50, 110, 500, 140]},
                   {"key": "detail", "kind": "text", "label_en": "Request details", "question_en": "What help do you need?", "personal": False, "page": 0, "box": [50, 170, 500, 230]}]}
store.save_template("demo-form", data["title"], data, pdf=pdf.tobytes(), active=True, by="reviewer@example.test")
templates.register("demo-form", data)

if __name__ == "__main__":
    import uvicorn
    print("Disposable review database:", runtime, flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
