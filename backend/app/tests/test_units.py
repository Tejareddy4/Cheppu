from app.graph.confirmer import interpret
from app.graph.state import Conv
from app.graph.classifier import classify_rules
from app.services.privacy import redact
from app.services.village_match import match


def test_village_match():
    assert match("village", "రామాపురం")["village"] == "రామాపురం"
    assert match("village", "not a place") is None


def test_privacy_redaction():
    result = redact("ఆధార్ 1234 5678 9012 OTP 445566")
    assert "1234" not in result and "445566" not in result


def test_confirmer_interpretation():
    conv = Conv(id="unit", step="CONFIRM_VALUE")
    assert interpret("అవును", conv)["intent"] == "yes"
    corrected = interpret("కాదు, సీతారాంపురం", conv)
    assert corrected == {"intent": "no", "rest": "సీతారాంపురం"}


def test_rule_classifier():
    assert classify_rules("పెన్షన్ రావట్లేదు").types == ["pension_stopped"]
    assert classify_rules("ఉద్యోగం కావాలి").unsupported


def test_pdf_renders_only_when_the_letter_changes(monkeypatch):
    from app.config import PDF_DIR
    from app.graph.state import Letter
    from app.services import pdf

    calls = []
    monkeypatch.setattr(pdf, "make_pdf", lambda sid, letter: (calls.append(sid), PDF_DIR.mkdir(parents=True, exist_ok=True),
                                                             (PDF_DIR / f"{sid}.pdf").write_bytes(b"%PDF")))
    letter = Letter(date="1", from_lines=["a"], to="b", subject="s", body="x", enclosures=[], signer="a", readback="r")
    assert pdf.ensure_pdf("cache-test", letter) and not pdf.ensure_pdf("cache-test", letter)
    assert pdf.ensure_pdf("cache-test", letter.model_copy(update={"body": "y"}))
    assert calls == ["cache-test", "cache-test"]


def test_reply_comes_first_and_voice_follows(client, monkeypatch):
    import threading

    from app import config
    from app.services import tts

    gate = threading.Event()
    monkeypatch.setattr(config, "speech_available", lambda: True)
    monkeypatch.setattr(tts, "speak", lambda text, lang, age=None: gate.wait(5) and "QUJD")
    r = client.post("/api/session", json={"lang": "en-IN", "speak": "later"}).json()
    assert r["audio"] is None and r["audio_pending"] and r["reply"]  # text did not wait for the voice
    gate.set()
    assert client.get(f"/api/session/{r['session_id']}/speech").json() == {"audio": "QUJD", "audio_mime": "audio/wav"}
    assert client.get("/api/session/nope/speech").status_code == 404
    client.delete(f"/api/session/{r['session_id']}")


def test_speech_tries_sarvam_first_then_gemini(monkeypatch):
    from app import config
    from app.services import stt, tts

    monkeypatch.setattr(config, "speech_order", lambda: ["sarvam", "gemini"])
    tried = []

    def sarvam_down(*a, **k):
        tried.append("sarvam")
        raise RuntimeError("sarvam down")

    monkeypatch.setattr(stt, "_sarvam", sarvam_down)
    monkeypatch.setattr(stt, "_gemini", lambda *a, **k: (tried.append("gemini"), ("namaste", "te-IN", None))[1])
    assert stt.transcribe(b"x") == ("namaste", "te-IN", None)
    assert tried == ["sarvam", "gemini"]

    tried.clear()
    monkeypatch.setattr(config, "speech_available", lambda: True)
    monkeypatch.setattr(tts, "_one", sarvam_down)
    monkeypatch.setattr(tts, "_gemini_one", lambda text, age=None: (tried.append("gemini"), b"WAV")[1])
    monkeypatch.setattr(tts, "_join_wavs", lambda wavs: wavs[0])
    assert tts.speak("fallback test line", "te-IN") == "V0FW"
    assert tried == ["sarvam", "gemini"]
