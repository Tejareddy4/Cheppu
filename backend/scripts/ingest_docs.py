"""Load policy documents into Neon for RAG answers.

Sources: the office + document checklist of every request type (from i18n.json, English), and every .md / .txt
file in app/data/policies/ except README.md (put real MRO / MAO / MPDO circulars and checklists there).

Run from backend/:  python scripts/ingest_docs.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config  # noqa: E402
from app.services import rag, store  # noqa: E402


def main() -> None:
    if not (store.PG and config.GEMINI_API_KEY):
        sys.exit("Needs DATABASE_URL (Neon) and GEMINI_API_KEY in .env")
    for name, text in rag.builtin_sources().items():
        print(f"{name}: {rag.ingest(name, text)} chunk(s)")


if __name__ == "__main__":
    main()
