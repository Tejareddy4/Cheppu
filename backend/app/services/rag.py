"""Answer office/document/policy questions from ingested documents (Gemini embeddings + Neon pgvector)."""
import logging

import httpx
from pydantic import BaseModel

from app import config
from app.services import i18n, store
from app.services.llm import json_call

log = logging.getLogger("cheppu.rag")


def embed(text: str, task: str = "RETRIEVAL_QUERY") -> list[float]:
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_EMBED_MODEL}:embedContent",
        headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=15,
        json={"content": {"parts": [{"text": text}]}, "taskType": task, "outputDimensionality": 768},
    )
    r.raise_for_status()
    return r.json()["embedding"]["values"]


class Answer(BaseModel):
    answer: str


def answer(question: str, lang: str) -> str:
    """Short spoken answer in the user's language; says it does not know when the documents do not cover it."""
    name = i18n.pack(lang)["name_en"]
    try:
        hits = store.search_chunks(embed(question)) if config.GEMINI_API_KEY else []
    except Exception as e:
        log.warning("RAG search failed: %s", e)
        hits = []
    if not hits or not config.USE_LLM:
        return i18n.ui(lang, "rag_unknown")
    context = "\n\n".join(f"[{src}]\n{text}" for src, text in hits)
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
