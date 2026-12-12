"""Answer office/document/policy questions from ingested documents (Gemini embeddings + Neon pgvector)."""
import logging
import time

from pydantic import BaseModel

from app import config
from app.services import http, i18n, store
from app.services.llm import json_call

log = logging.getLogger("cheppu.rag")


def embed(text: str, task: str = "RETRIEVAL_QUERY") -> list[float]:
    from app.services import ai

    t0 = time.monotonic()
    r = http.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_EMBED_MODEL}:embedContent",
        headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=15,
        json={"content": {"parts": [{"text": text}]}, "taskType": task, "outputDimensionality": 768},
    )
    ai.record("embed", config.GEMINI_EMBED_MODEL, t0, r.is_success, len(text) // 4)  # ponytail: ~4 chars a token, the API returns no count
    r.raise_for_status()
    return r.json()["embedding"]["values"]


def chunks(text: str, size: int = 900) -> list[str]:
    """Split on blank lines into pieces of about `size` characters."""
    out, cur = [], ""
    for para in (p.strip() for p in text.split("\n\n")):
        if cur and len(cur) + len(para) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}".strip()
    return out + ([cur] if cur else [])


def ingest(source: str, text: str) -> int:
    """Replace one knowledge-base document. Returns the number of chunks."""
    parts = chunks(text)
    store.put_chunks(source, [(c, embed(c, "RETRIEVAL_DOCUMENT")) for c in parts])
    return len(parts)


def search(query: str, k: int = 4) -> list[dict]:
    return [{"source": s, "text": t, "score": round(float(sc), 4)} for s, t, sc in store.search_chunks(embed(query), k)]


class Answer(BaseModel):
    answer: str


def answer(question: str, lang: str, channel: str | None = None) -> str:
    """Short spoken answer in the user's language; says it does not know when the documents do not cover it.
    With a channel, the (already redacted) question and whether it was answered are logged for /admin Calls."""
    out = _answer(question, lang)
    if channel:
        try:
            store.log_question(channel, lang, question, out != i18n.ui(lang, "rag_unknown"))
        except Exception as e:
            log.warning("question log failed: %s", e)
    return out


def _answer(question: str, lang: str) -> str:
    name = i18n.pack(lang)["name_en"]
    try:
        hits = store.search_chunks(embed(question)) if config.GEMINI_API_KEY else []
    except Exception as e:
        log.warning("RAG search failed: %s", e)
        hits = []
    if not hits or not config.USE_LLM:
        return i18n.ui(lang, "rag_unknown")
    context = "\n\n".join(f"[{src}]\n{text}" for src, text, _ in hits)
    system = (
        "You help rural citizens with government office work (MRO / Tahsildar, MAO, MPDO, panchayat). "
        "Answer ONLY from the documents below. If they do not answer it, say you do not know and that the office will confirm. "
        f"Reply in {name}, in at most 3 short spoken sentences, simple words, no lists, no markdown. "
        "Remind that office details are samples to verify if the document says so.\n\nDocuments:\n" + context
    )
    try:
        return json_call(system, question, Answer, max_tokens=400).answer.strip()
    except Exception as e:
        log.warning("RAG answer failed: %s", e)
        return i18n.ui(lang, "rag_unknown")


def builtin_sources() -> dict[str, str]:
    docs = {}
    for key, t in i18n.pack("en-IN")["types"].items():
        docs[f"checklist:{key}"] = (
            f"Request: {t['title']}\nWhere to submit: {t['office']}\n"
            "Documents required:\n" + "\n".join(f"- {d}" for d in t["documents"])
        )
    for p in sorted((config.APP_DIR / "data" / "policies").glob("*")):
        if p.suffix.lower() in (".md", ".txt") and p.name.lower() != "readme.md":
            docs[p.name] = p.read_text(encoding="utf-8")
    return docs
