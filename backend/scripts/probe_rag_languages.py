"""Read-only, live-provider diagnostic of current public RAG across 11 languages.

Calls configured embedding/answer providers (billable). Does not publish or record turns.
Outputs observations, not an automated correctness score.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from app import config
from app.services import ai, quality, rag, store

QUESTIONS = [
    ("en-IN", "What documents do I need for an income certificate?"),
    ("te-IN", "ఆదాయ ధృవీకరణ పత్రం కోసం ఏ పత్రాలు కావాలి?"),
    ("hi-IN", "आय प्रमाण पत्र के लिए कौन से दस्तावेज चाहिए?"),
    ("ta-IN", "வருமானச் சான்றிதழ் பெற என்ன ஆவணங்கள் தேவை?"),
    ("kn-IN", "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರಕ್ಕೆ ಯಾವ ದಾಖಲೆಗಳು ಬೇಕು?"),
    ("ml-IN", "വരുമാന സർട്ടിഫിക്കറ്റിന് എന്തെല്ലാം രേഖകൾ വേണം?"),
    ("mr-IN", "उत्पन्न प्रमाणपत्रासाठी कोणती कागदपत्रे लागतात?"),
    ("gu-IN", "આવકના પ્રમાણપત્ર માટે કયા દસ્તાવેજો જોઈએ?"),
    ("bn-IN", "আয়ের শংসাপত্রের জন্য কী কী নথি লাগবে?"),
    ("od-IN", "ଆୟ ପ୍ରମାଣପତ୍ର ପାଇଁ କେଉଁ କାଗଜପତ୍ର ଦରକାର?"),
    ("pa-IN", "ਆਮਦਨ ਸਰਟੀਫਿਕੇਟ ਲਈ ਕਿਹੜੇ ਦਸਤਾਵੇਜ਼ ਚਾਹੀਦੇ ਹਨ?"),
    ("te-IN", "మా వీధిలో దీపాలు వెలగడం లేదు. ఎవరికి ఫిర్యాదు చేయాలి?"),
    ("en-IN", "Can I update my mobile income certificate?"),
    ("en-IN", "Who will attend the village meeting?"),
    ("en-IN", "What documents are required for employment exchange registration?"),
    ("en-IN", "What is the fee for an income certificate?"),
]


def main():
    if not config.DATABASE_URL:
        raise SystemExit("DATABASE_URL is required for this read-only diagnostic.")
    store._ready = True
    store._connect = lambda: psycopg.connect(config.DATABASE_URL, autocommit=True,
                                           options="-c default_transaction_read_only=on")
    ai.record = lambda *args, **kwargs: None
    quality.enabled = lambda: False
    output = Path(__file__).resolve().parents[2] / "docs" / "rag-audit-2026-12-13" / "live-language-probes.json"
    output.parent.mkdir(parents=True, exist_ok=True)

    def probe(item):
        lang, question = item
        start = time.monotonic()
        try:
            hits = rag.search(question)
            answer = rag.answer_from(question, lang, hits)
            return {"lang": lang, "question": question, "answer": answer,
                    "sources": [{k: h[k] for k in ("source", "score", "by", "used")} for h in hits],
                    "elapsed_seconds": round(time.monotonic() - start, 2)}
        except Exception as e:
            return {"lang": lang, "question": question, "error_type": type(e).__name__}

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(probe, QUESTIONS))
    output.write_text(json.dumps({"scope": "Current public retrieval and answer generation; no phone ASR/TTS, no automated correctness grading.",
                                 "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    for result in results:
        print(json.dumps({k: v for k, v in result.items() if k != "sources"}, ensure_ascii=False))
    if store._pg_conn:
        store._pg_conn.close()


if __name__ == "__main__":
    main()
