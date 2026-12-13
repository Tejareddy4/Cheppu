"""Isolated multilingual benchmark. Default: offline keyword retrieval. --live: real embeddings, answers and judge.

Uses synthetic fixtures, a temporary SQLite DB and no production writes. Existing provider credentials are used only with --live.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="cheppu-quality-") as temp:
        os.environ.update(DATABASE_URL="", DB_PATH=str(Path(temp) / "test.db"), MOCK_MODE="false" if args.live else "true", FORMS_AUTOSCAN="false")
        from app import config
        from app.services import evaluation, quality, rag, store
        store.log_ai = lambda *args: None  # benchmark usage stays out of production and no background DB writer outlives the temp directory

        fixture = json.loads((Path(__file__).resolve().parents[1] / "app/tests/fixtures/quality_benchmark.json").read_text(encoding="utf-8"))
        docs = fixture["documents"]
        # Inject the fixture corpus at the storage boundary; chunking, ranking and answering are the production functions.
        rag.public_sources = lambda: {}
        store.kb_all = lambda: [(i, name, text) for i, (name, text) in enumerate(docs.items())]
        store.kb_fingerprint = lambda: ("quality-benchmark-v1", len(docs))
        rag._corpus = None
        rag._embeddings.clear()
        if not args.live:
            config.GEMINI_API_KEY = ""
        elif not config.USE_LLM:
            raise SystemExit("No configured text provider; no live score was produced.")
        if args.live and config.GEMINI_API_KEY:
            vectors = {name: rag.embed(text, "RETRIEVAL_DOCUMENT") for name, text in docs.items()}
            def vector_search(query, limit):
                def cosine(v):
                    return sum(a * b for a, b in zip(query, v)) / (math.sqrt(sum(x*x for x in query)) * math.sqrt(sum(x*x for x in v)))
                return sorted([(i, name, docs[name], cosine(v)) for i, (name, v) in enumerate(vectors.items())], key=lambda row: -row[3])[:limit]
            store.search_chunks = vector_search
        results = []
        for case in fixture["cases"]:
            started = time.perf_counter()
            try:
                query = case["question"]
                if case.get("history"):
                    query = case["history"] + "\nCurrent question: " + query
                with quality.evaluation():
                    hits = rag.search(query)
                    used = [h["source"] for h in hits if h["used"]]
                    retrieval_ok = case["source"] in used if case["source"] else not used
                    result = {"id": case["id"], "group": case.get("group", "development"), "lang": case["lang"], "retrieval_passed": retrieval_ok, "retrieved_sources": used}
                    if args.live:
                        answer = rag.answer(case["question"], case["lang"], history=case.get("history", ""))
                        evidence = docs.get(case["source"], "The handbook covers office hours, income certificates, water complaints, pension status and a village meeting only. It does not cover sports.")
                        result.update(evaluation.judge({**case, "evidence": evidence, "expect_refusal": case["source"] is None}, answer), answer=answer)
                        result["passed"] = result["passed"] and retrieval_ok
                    else:
                        result["passed"] = retrieval_ok
                results.append({**result, "ms": round((time.perf_counter() - started) * 1000)})
            except Exception as exc:
                results.append({"id": case["id"], "passed": False, "error": type(exc).__name__})
            print(f"{case['id']}: {'PASS' if results[-1]['passed'] else 'FAIL'}", flush=True)
        rate = round(100 * sum(r["passed"] for r in results) / len(results), 1)
        report = {"mode": "live synthetic RAG + model judge" if args.live else "offline keyword retrieval only", "fixture": fixture["description"],
                  "cases": len(results), "passed": sum(r["passed"] for r in results), "pass_rate": rate, "target": 90,
                  "target_met": rate >= 90, "models": {"text": config.GEMINI_MODELS if args.live else [], "embedding": config.GEMINI_EMBED_MODEL if args.live and config.GEMINI_API_KEY else None},
                  "limitations": "Synthetic English, Telugu and Hindi cases. Not production factual accuracy, acoustic voice quality or server latency. Model judgments need human review.", "results": results}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{report['mode']}: {report['passed']}/{len(results)} ({rate}%)")
        return 0 if rate >= 90 else 1


if __name__ == "__main__":
    raise SystemExit(main())
