# Policy documents for RAG

Put official checklists, circulars and service rules here as `.md` or `.txt` files. Examples: MRO/Tahsildar certificates, MAO crop insurance, MPDO pensions. Paragraphs are separated by a blank line.

Then run this from `backend/`:

```bash
python scripts/ingest_docs.py
```

Run it again after any change. Each file replaces its own earlier chunks.

This README is not ingested. Only files you add here and the built-in request-type checklists are ingested.
