import base64
import io
import wave

import httpx
import pytest
from pydantic import BaseModel

from app import config
from app.services import http, llm, stt, tts


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    monkeypatch.setattr(config, "provider_cooldowns", {})
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(config, "USE_SARVAM", True)
    for key in ("GEMINI_API_KEY", "SARVAM_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setattr(config, key, "test-key")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(tts, "_cache", {})


def down(*args, **kwargs):
    raise httpx.ReadTimeout("test outage")


class Reply(BaseModel):
    answer: str


def test_text_fails_over_on_bad_json_and_timeout(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "_gemini", lambda *a: "not JSON")

    def chat(provider, *args):
        calls.append(provider)
        if provider == "sarvam":
            return down()
        return '{"answer":"Bring your reference."}'

    monkeypatch.setattr(llm, "_chat", chat)
    assert llm.json_call("Use office documents", "What should I bring?", Reply).answer == "Bring your reference."
    assert calls == ["sarvam", "openai"]
    assert config.text_order() == ["openai"]


def test_text_all_down_raises_for_callers_local_fallback(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", down)
    monkeypatch.setattr(llm, "_chat", down)
    with pytest.raises(RuntimeError, match="All configured"):
        llm.json_call("system", "question", Reply)


def test_speech_reaches_openai_and_all_down_returns_no_audio(monkeypatch):
    monkeypatch.setattr(tts, "_one", down)
    monkeypatch.setattr(tts, "_gemini_one", down)
    monkeypatch.setattr(tts, "_openai_one", lambda text: b"WAV")
    assert tts.speak("Hello") == base64.b64encode(b"WAV").decode()
    assert config.provider_ready("stt", "sarvam")  # synthesis failure does not disable listening
    monkeypatch.setattr(tts, "_openai_one", down)
    assert tts.speak("Another question") is None
    assert tts.speak("Hello") == base64.b64encode(b"WAV").decode()  # cached replies still work


def test_transcription_preserves_language_and_all_down_raises(monkeypatch):
    monkeypatch.setattr(stt, "_sarvam", down)
    monkeypatch.setattr(stt, "_gemini", down)
    monkeypatch.setattr(stt, "_openai", lambda audio, filename, mime, lang: ("hello", lang, None))
    assert stt.transcribe(b"audio", lang="te-IN") == ("hello", "te-IN", None)
    monkeypatch.setattr(stt, "_openai", down)
    with pytest.raises(httpx.ReadTimeout):
        stt.transcribe(b"audio")
    assert not config.speech_available()


def test_cooldown_recovers_and_auth_failures_wait_longer(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(config.time, "monotonic", lambda: now[0])
    config.provider_failed("tts", "sarvam", RuntimeError())
    assert not config.provider_ready("tts", "sarvam")
    now[0] += 61
    assert config.provider_ready("tts", "sarvam")
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.test"))
    config.provider_failed("tts", "sarvam", httpx.HTTPStatusError("quota", request=response.request, response=response))
    now[0] += 61
    assert not config.provider_ready("tts", "sarvam")
    now[0] += 240
    assert config.provider_ready("tts", "sarvam")


def test_only_openai_configuration_is_usable(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "SARVAM_API_KEY", "")
    monkeypatch.setattr(config, "_mock", "")
    # refresh mutates derived settings; restore them after the test.
    for name in ("MOCK_MODE", "LLM_PROVIDER", "SPEECH_PROVIDER"):
        monkeypatch.setattr(config, name, getattr(config, name))
    config.refresh()
    assert not config.MOCK_MODE
    assert config.text_order() == config.speech_order() == ["openai"]


def test_openai_and_sarvam_adapters_use_bounded_requests(monkeypatch):
    calls = []
    wav = io.BytesIO()
    with wave.open(wav, "wb") as audio:
        audio.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x00" * 10)

    def post(url, **kwargs):
        calls.append((url, kwargs))
        request = httpx.Request("POST", url)
        if url.endswith("/speech"):
            return httpx.Response(200, content=wav.getvalue(), request=request)
        return httpx.Response(200, json={"text": "hello", "choices": [{"message": {"content": '{"answer":"hello"}'}}]}, request=request)

    monkeypatch.setattr(http, "post", post)
    assert tts._openai_one("hello") == wav.getvalue()
    assert stt._openai(b"test", "voice.wav", "audio/wav", "te-IN") == ("hello", "te-IN", None)
    assert llm._chat("sarvam", "system", "question", 400, Reply.model_json_schema()) == '{"answer":"hello"}'
    assert all(kw["timeout"] == 8 for _, kw in calls)
    assert calls[1][1]["data"]["language"] == "te"
    assert calls[2][1]["json"]["response_format"]["json_schema"]["schema"] == Reply.model_json_schema()


def test_gemini_quota_and_transport_errors_try_next_model(monkeypatch):
    from app.services import ai
    monkeypatch.setattr(llm, "_cool", {})
    monkeypatch.setattr(llm, "_good", {})
    monkeypatch.setattr(ai, "record", lambda *args: None)
    tried = []

    def post(model, body, timeout):
        tried.append(model)
        if model == "offline":
            raise httpx.ConnectError("offline")
        return httpx.Response(429 if model == "quota" else 200,
                              json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
                              request=httpx.Request("POST", "https://example.test"))

    monkeypatch.setattr(llm, "_post", post)
    assert llm.gemini_generate(["quota", "offline", "working"], {}) == [{"text": "ok"}]
    assert tried == ["quota", "offline", "working"]


def test_voice_limits_and_chat_history_are_validated(client, monkeypatch):
    from app.services import rag
    calls = []
    monkeypatch.setattr(rag, "answer", lambda question, lang, channel, **kw: calls.append((question, kw)) or "Office will confirm.")
    assert client.post("/api/voice/speak", json={"text": "x" * 901}).status_code == 422
    result = client.post("/api/ask", json={"question": "Which office?", "lang": "en-IN",
                                          "history": [{"question": "Pension documents?", "answer": "Please check."}]})
    assert result.json()["answer"] == "Office will confirm."
    assert "Pension documents?" in calls[0][1]["history"]
    assert client.post("/api/ask", json={"question": "hello", "history": [{"question": "hi", "answer": "ok"}] * 5}).status_code == 422
