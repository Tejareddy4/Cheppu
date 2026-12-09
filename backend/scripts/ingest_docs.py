"""Load policy documents into Neon for RAG answers.

Sources: the office + document checklist of every request type (from i18n.json, English), and every .md / .txt
file in app/data/policies/ except README.md (put real MRO / MAO / MPDO circulars and checklists there).

Run from backend/:  python scripts/ingest_docs.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config  # noqa: E402
from app.services import i18n, rag, store  # noqa: E402

POLICIES = config.APP_DIR / "data" / "policies"


def chunks(text: str, size: int = 900) -> list[str]:
    out, cur = [], ""
    for para in (p.strip() for p in text.split("\n\n")):
        if cur and len(cur) + len(para) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}".strip()
    return out + ([cur] if cur else [])


def sources() -> dict[str, str]:
    docs = {}
    for key, t in i18n.pack("en-IN")["types"].items():
        docs[f"checklist:{key}"] = (
            f"Request: {t['title']}\nWhere to submit: {t['office']}\n"
            "Documents required:\n" + "\n".join(f"- {d}" for d in t["documents"])
        )
    for p in sorted(POLICIES.glob("*")):
        if p.suffix.lower() in (".md", ".txt") and p.name.lower() != "readme.md":
            docs[p.name] = p.read_text(encoding="utf-8")
    return docs


def main() -> None:
    if not (store.PG and config.GEMINI_API_KEY):
        sys.exit("Needs DATABASE_URL (Neon) and GEMINI_API_KEY in .env")
    for name, text in sources().items():
        parts = chunks(text)
        store.put_chunks(name, [(c, rag.embed(c, "RETRIEVAL_DOCUMENT")) for c in parts])
        print(f"{name}: {len(parts)} chunk(s)")


if __name__ == "__main__":
    main()
