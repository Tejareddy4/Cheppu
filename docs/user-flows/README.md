# Cheppu user-flow review

Captured **13 December 2026**, against application commit **4f3ff86**, including PRs #40–#42. This is a local walkthrough with synthetic records, a disposable SQLite database and disabled external credentials.

- [Open the PDF guide](Cheppu-user-flows.pdf)
- [Open the standalone HTML guide](walkthrough.html) — download and open in a browser; images are embedded.
- [Screenshot manifest](manifest.json) — screen names, routes, viewport, execution mode and captions.
- [Individual screenshots](screenshots)
- [Validation summary](validation.json)
- [Synthetic application letter](demo-letter.pdf) and [synthetic filled form](demo-filled-form.pdf)

The guide contains the step-by-step coverage table, screenshot index and remaining staging checks. It is ready for a team walkthrough; it is not a production-readiness certificate.

## What was exercised

| Area | Completed checks | Boundary |
| --- | --- | --- |
| Citizen portal | Language onboarding, navigation, service details, negative eligibility, saved-check deletion, notices, meetings, forms, contact, unknown route | Official content was not re-verified in this review |
| Chat | Local fallback, unsupported question, conversation deletion, follow-up context, API failure, cancellation | Context/error scenarios also use explicit fixtures; live RAG quality was not rescored |
| Application | Typed complaint through classification, collection, confirmation, summary, draft review, completion and PDF download | Mock drafting; physical speech and native print/share not exercised |
| Identity | Pension conversation opens the optional ID gate; “later” persists a skipped result | No real ID photo, camera or live OCR |
| Forms and tracking | Fill/download synthetic form, reference, mobile-only privacy, unmatched reference, full status, citizen “not fixed” feedback | Real government form ingestion not exercised |
| Callback | Consent, durable local receipt, stable retry identity, staff resolution UI | Staff-resolution response is a fixture; no call placed |
| Front desk | Walk-in, token creation, call next, served | Local queue only |
| Cases | Assignment, acknowledgement, decision note, closure and citizen feedback | External notifications disabled |
| Publication | Notice create/public view/edit/remove; meeting create/public view/agenda | Vector indexing unavailable in SQLite; invitation link checked without sending |
| Quality | Evidence display, missing-information leads, persisted correction, approved case creation, mobile evaluation UI | Evaluation run display uses fixtures; no new live evaluation score |
| WhatsApp | Connection/error screens, inbox, recipient isolation, templates, takeover/resume, uncertain sends, stale/deleted conversation, mobile | Simulated provider throughout; no linking or real messages |
| Campaigns | Create an empty draft | No recipients or outbound calls |
| Staff access and navigation | Anonymous API rejection, signed-out screen, all fifteen staff destinations | Real Neon Auth sign-in/sign-out and every editor option need staging checks |
| Accessibility and languages | Keyboard focus, Escape, microphone denial, late permission cancellation, larger text, contrast, mobile fit, eleven language choices and blocked storage | Chromium automation; no claim of a complete accessibility audit or device matrix |

Backend: **416 passed, 4 skipped**. Frontend: **41 passed**. Production frontend build passed with the existing bundle-size warning. Browser suites for portal, languages, callbacks, quality, WhatsApp and public-page recovery passed. Capture-script selector errors encountered during preparation were corrected; they did not require application changes.

The earlier live synthetic RAG evaluation is documented in [Conversation quality](../../CONVERSATION_QUALITY.md). Its 40-case result was not rerun for this documentation task. A simulated `1/1` result in this guide demonstrates the UI only. Local mock timings must not be used to compare Neon with AWS or to claim production voice latency.

## Reproduce locally

Use the repository's existing backend dependencies, frontend dependencies and Playwright Chromium. The capture scripts additionally use `requests` and PyMuPDF (`fitz`), already used by this project's tooling. Build the frontend first:

```powershell
cd frontend
npm ci
npm run build
cd ..
python scripts/flow_review/serve.py
```

Leave that server running on **127.0.0.1:8765**. It creates a new temporary database, blanks provider credentials, and applies a local-only test identity. Do not expose this review server to the network. It does not load production records.

In a second terminal, run the capture scripts **sequentially**, starting with a fresh review server for each complete reproduction:

```powershell
python scripts/flow_review/capture.py public admin kiosk
python scripts/flow_review/actions.py
python scripts/flow_review/staff.py
python scripts/flow_review/fixtures.py
python scripts/flow_review/recovery.py
python scripts/flow_review/identity.py
python scripts/flow_review/access.py
python frontend/tests/language-browser.py http://127.0.0.1:8765
python scripts/flow_review/build.py
```

The fixture scripts reuse existing browser assertions by inserting screenshot calls at known checkpoints; they fail if a checkpoint changes. Synthetic provider states are labeled in each image caption. Stop the server with Ctrl+C when finished. Its disposable database remains in the printed temporary directory; no production cleanup is needed.

`build.py` regenerates HTML, PDF, the manifest and validation summary, verifies the PDF page count and nonempty text, and renders sample pages for visual inspection. Review those samples before sharing a new capture. Test counts in the report describe this dated review; update them after rerunning the suites on a newer baseline.

## Before a live pilot

Complete real Neon Auth, microphone/speaker, voice-provider reconnect, camera/OCR, PostgreSQL/indexing and authorized test-recipient delivery checks in staging. Measure end-of-speech to first audible response at p50/p95 with warm and cold runs. Validate source ownership, jurisdiction and effective dates, then evaluate held-out questions against the requested 90% gate. A passing score does not establish 100% factual accuracy.
