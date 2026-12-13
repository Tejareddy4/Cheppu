"""Export public RAG evidence and run title-retrieval diagnostics without database writes.

Run from the repo root: python backend/scripts/audit_rag_knowledge.py
This exports published material, not private admin records or call transcripts.
"""
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg
from app import config
from app.services import i18n, rag, store


def main():
    if not config.DATABASE_URL:
        raise SystemExit("DATABASE_URL is required for this read-only audit.")
    output = Path(__file__).resolve().parents[2] / "docs" / "rag-audit-2026-12-13"
    output.mkdir(parents=True, exist_ok=True)
    # Bypass application schema initialization; PostgreSQL also rejects all writes.
    store._ready = True
    store._connect = lambda: psycopg.connect(
        config.DATABASE_URL, autocommit=True,
        options="-c default_transaction_read_only=on",
    )
    public = rag.public_sources()
    indexed = dict(store._run("SELECT source, content FROM doc_texts", fetch=True))
    chunks = store._run("SELECT source, count(*) FROM doc_chunks GROUP BY source", fetch=True)
    forms = store.list_templates(active_only=True)
    current = {s: t for s, t in indexed.items() if not s.startswith(("admin:", *rag._PUBLIC_PREFIXES))}
    current.update(public)
    (output / "knowledge-base.json").write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    preamble = "# Current public knowledge base\n\nSnapshot: 13 December 2026. These are existing application records, not independently verified rules. SAMPLE warnings are preserved. Private admin records and inactive forms are excluded.\n\n"
    (output / "knowledge-base.md").write_text(preamble + "\n\n".join(f"## {s}\n\n{t}" for s, t in current.items()), encoding="utf-8")
    coverage = []
    probes = []
    for form in forms:
        d, source = form["data"], "Form: " + form["id"]
        coverage.append({
            "id": form["id"], "title": form["title"],
            "description": bool(d.get("description")), "office": bool(d.get("office")),
            "document_count": len(d.get("documents", [])), "field_count": len(d.get("fields", [])),
            "translated_title_languages": ",".join(lang for lang in i18n.LANGS if d.get("i18n", {}).get(lang, {}).get("title")),
            "source_metadata_keys": ",".join(k for k in d if any(x in k.lower() for x in ("source", "url", "verified", "jurisdiction"))),
            "indexed": source in indexed, "index_matches_current": indexed.get(source) == public.get(source),
            "contains_sample_warning": "SAMPLE" in public.get(source, ""),
        })
        for lang in i18n.LANGS:
            title = d.get("i18n", {}).get(lang, {}).get("title")
            if lang == "en-IN":
                title = title or form["title"]
            probes.append((source, lang, title or ""))
    for key in config.offered():
        for lang in i18n.LANGS:
            probes.append(("checklist:" + key, lang, i18n.rtype(lang, key)["title"]))
    results = []
    for source, lang, query in probes:
        hits = rag._by_words(query, public) if query else []
        accepted = [h for h in hits if h[3] >= rag.MIN_WORDS][:4]
        results.append({"source": source, "lang": lang, "query": query,
                        "expected_source_in_accepted_top4": any(h[1] == source for h in accepted),
                        "top_source": hits[0][1] if hits else "", "top_word_share": round(hits[0][3], 4) if hits else 0})
    for name, rows in (("form-coverage.csv", coverage), ("keyword-title-probes.csv", results)):
        with (output / name).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    summary = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "indexed_documents": len(indexed), "indexed_chunks": sum(n for _, n in chunks),
        "private_admin_documents": sum(s.startswith("admin:") for s in indexed),
        "public_indexed_documents": sum(not s.startswith("admin:") for s in indexed),
        "current_public_documents": len(current), "active_forms": len(forms),
        "source_categories": dict(Counter(s.split(":")[0] for s in current)),
        "stale_public_index_sources": [s for s in public if indexed.get(s) != public[s]],
        "obsolete_public_index_sources": [s for s in indexed if s.startswith(rag._PUBLIC_PREFIXES) and s not in public],
        "sample_sources": [s for s, t in current.items() if "SAMPLE" in t],
        "keyword_title_probes": {
            lang: {"passed": sum(r["expected_source_in_accepted_top4"] for r in results if r["lang"] == lang),
                   "total": sum(r["lang"] == lang for r in results)} for lang in i18n.LANGS
        },
        "diagnostic_limit": "Exact translated-title lookup only; not a factual answer test, natural-question benchmark, or live voice test.",
    }
    (output / "inventory.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if store._pg_conn:
        store._pg_conn.close()


if __name__ == "__main__":
    main()
