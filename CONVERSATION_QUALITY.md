# Conversation quality and Tourism bot comparison

The current branch adds an admin **Conversation quality** page at `/admin/quality`. It records actual answers, their retrieved evidence and processing times, helps staff research missing answers, and turns reviewed questions into repeatable RAG tests. Reviews never automatically publish facts into the citizen knowledge base.

## What we reused

Reviewed the sibling `Tourism_bot/Tourism_bot_api/app/tourism/services/analytics.py`, `services/evaluation.py` and `api/admin.py`. Tourism content, credentials, databases and crawlers were not imported: their facts do not establish the rules of a government office.

| Area | Tourism bot approach | Cheppu implementation and choice |
| --- | --- | --- |
| Conversations | Sessions, questions, outcomes and feedback | Linked turns with actual returned answer, language, channel, surface, input mode, retrieved excerpts, model attempts and review status. Browser-supplied history is labelled untrusted. |
| Analytics | Answered/unanswered counts, feedback and latency | Outcome counts and p50/p95 processing times. Correctness uses explicit staff reviews; an answer with no downvote is not proof of correctness. |
| Missing knowledge | Repeated gaps and suggested source sites | Group exact normalized questions by language, preserving numbers and word order. Prioritize repetition; show existing service reference links as research leads. |
| Evidence | Source references and expected answers | Staff records an HTTPS source, evidence excerpt and correction. Verify jurisdiction and effective date, then publish separately through Knowledge base. |
| Evaluation | Fact-level judge, completeness, precision/F1 and numeric checks | Reviewed facts plus evidence; factual F1 must reach 90, with no unsupported claims, contradictions or missing expected numbers. Provider/judge failures count as failures. |
| Retrieval speed | Tourism-specific retrieval/caching | Keep Cheppu's parallel BM25 and semantic retrieval, reciprocal-rank fusion and pgvector HNSW. Add a bounded 120-second query-embedding cache (128 entries); always search current documents. |
| Learning loop | Evaluation and feedback records | Conversation → evidence review → approved test → publish verified KB correction → rerun tests. Generated answers never train or populate the KB automatically. |

## Coverage and operator workflow

Citizen chat records typed and voice-transcribed questions under one random conversation ID. Eligibility records submitted conversational replies and the next question/outcome, not the whole accumulated form dictionary. Application sessions record conversational turns and their workflow step. Phone knowledge lookups record the answer actually returned, including a timeout fallback; a late model answer is not recorded as something the caller heard. Existing full phone and WhatsApp transcripts remain in Calls and WhatsApp. Deterministic phone tools continue using their existing analytics; this is not a new full audio transcript system.

Open a missing/incorrect turn, inspect its evidence and research leads, and check the issuing office's current circular or service checklist. Mark it correct or resolved only with a source and excerpt. Save expected facts, one per line, as a regression case. Publish any approved knowledge correction in Knowledge base, then run up to 20 selected cases. These cases replay the website's knowledge-answer path, including its existing published-record fallback. Eligibility/application workflow turns use their existing workflow tests rather than being replayed as knowledge questions.

The merges from current `main` preserve published-record answers, form descriptions, department routing, case stages, danger-first messages, smarter questions and provider backups. Quality records include the final fallback answer and any safety prefix actually returned, rather than only the earlier RAG or planner output. Provider worker threads carry the conversation context so their model timings remain associated with the right turn.

## Privacy and operational limits

- Admin authentication protects evidence, exports, reviews and tests. Text uses the existing phone/ID/OTP/credential/link redaction plus email redaction; it is not guaranteed anonymization of names or addresses. Payloads use existing encryption when `DATA_KEY` is configured. No raw audio is retained by this feature.
- Public chat and eligibility disclose review recording and offer deletion. The random chat ID is a deletion capability; there is no public transcript-read endpoint. Deletion removes associated quality turns, approved cases and linked question logs. Tombstones block late responses from recreating deleted records. Historical logs predating conversation IDs cannot be associated retroactively.
- Public IDs are kept in the current page's memory. Reloading or clearing the local conversation loses its deletion handle. Recording is best effort: storage errors must not prevent a citizen receiving an answer.
- Dashboard/export metrics cover the newest 1,000 turns in the selected period/conversation; truncation is explicit. Text/language/channel filters affect the displayed list/export, not the metric denominator. The UI lists the newest 200 cases and 20 runs. No automatic retention purge is introduced.
- Shortcut: evaluation uses one in-process runner and background tasks. A restart can interrupt a run; an unfinished run is never a pass. Add a database lease and durable job queue before using multiple workers for evaluations. Existing database access is serialized by a process lock and reuses a PostgreSQL connection.
- The number check conservatively requires the expected digit tokens. Equivalent words such as “twenty” may fail; additional false numbers still depend on the judge. Staff should inspect failures and samples of passes. Redaction/truncation can remove evidence needed for a test; choose non-sensitive cases.

## Validation recorded on 13 December 2026

| Check | Result | Meaning |
| --- | --- | --- |
| Live synthetic English/Telugu/Hindi RAG benchmark | **40/40 passed (100%)**, target ≥90% | Configured answer providers and judge, real embeddings, fixture-only cosine search; rerun after the provider-backup merge. Not a production pgvector/load test. |
| Held-out subset | **10/10 passed** | Added after the development prompt/rubric fixes; no further answer/rubric tuning for these cases. |
| Offline keyword-only diagnostic | **20/40 passed (50%)** | Fails the target; semantic retrieval is important for these multilingual/paraphrase cases. This is a retrieval diagnostic, not an answer-quality score. |
| Backend regression suite after merging current main | **406 passed, 4 skipped** | Optional disposable-PostgreSQL checks skipped locally. |
| Frontend unit tests and production build | **34 passed; build passed** | Existing build warnings remain. |
| Browser workflow | **Passed at desktop and mobile widths** | Actual built frontend with synthetic intercepted APIs: review, evidence, case creation, run display, chat continuity and deletion. |

Committed reports: [live results](docs/quality-live-results.json), [offline diagnostic](docs/quality-offline-results.json), and [initial diagnostic](docs/quality-live-baseline.json). The initial 30-case run scored 14/30. Both the answer prompt and judge rubric changed after inspection (including removing unsupported office promises and excluding nonfactual requests from factual claims), so it is **not** an apples-to-apples accuracy comparison. The final report is one controlled run, not a claim of 100% real-world correctness. Generator and judge can share model biases. The reports' elapsed times include retrieval and evaluation calls and must not be presented as voice latency.

Reproduce from the repository root (live mode uses configured provider credentials and incurs API usage; both modes override the database with temporary SQLite and never publish the fixture):

```powershell
python backend/scripts/evaluate_quality.py --live --output docs/quality-live-results.json
python backend/scripts/evaluate_quality.py --output docs/quality-offline-results.json
```

The offline diagnostic currently exits nonzero because it misses the 90% gate. CI runs backend tests, frontend build/tests and the new browser workflow, without requiring live model credentials. No dependency was added.

## Voice latency and Neon versus AWS

The [user-flow review](docs/user-flows/README.md) demonstrates evidence review, correction, approved test-case creation and the evaluation UI, alongside the citizen and staff journeys. It distinguishes local API checks from simulated provider responses and lists the remaining staging checks.

We do not yet have measured production end-of-speech-to-first-audio latency. The dashboard measures recorded processing, retrieval and generation/model attempts; it excludes its own record persistence, microphone capture, playback and network travel. Measure actual voice turns across cold/warm starts and concurrency before choosing a database migration.

The inspected Neon deployment is on AWS Singapore, while this repository's demo deployment uses Hyderabad. Neon therefore already uses AWS infrastructure; moving to RDS is a different database operation, not automatically a speed improvement. First compare regional network time, suspended-compute activation, query time, lock contention, speech recognition, generation and speech playback. Neon documents [compute activation after idle](https://github.com/neondatabase/website/blob/main/content/docs/introduction/compute-lifecycle.md), [regional placement](https://neon.com/faster) and [connection pooling](https://github.com/neondatabase/website/blob/main/content/docs/connect/connection-pooling.md). Pooling does not remove the application's global lock.

This change adds evidence for that investigation and avoids repeated embedding calls. It does not change production Neon settings, migrate data, replace the speech providers or claim an end-to-end latency improvement. Next voice measurements should include Telugu/Hindi accents, noisy microphones, interruption handling and first audible response, alongside a staff-approved real-office test set.
