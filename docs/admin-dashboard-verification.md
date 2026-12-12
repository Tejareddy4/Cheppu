# Admin dashboard verification

Checked on 12 December 2026 on `feature/admin-dashboard`, continuing the local Claude and Codex sessions.

## Changes completed in this pass

- Correcting a citizen's name now updates `details.applicant_name`, which the conversation planner uses to prefill the next form. The profile editor shows one name field.
- Knowledge-document replacement and removal now keep chunks and original text in one Postgres transaction. A failed replacement preserves the previous document.
- Added an optional pgvector integration test file and updated the README for the current dashboard and test commands.

Both defects were reproduced with failing regression checks before the fixes.

## Verification

- **157 backend tests passed**, including two pgvector storage checks using `TEST_RAG_DATABASE_URL` against a disposable local database. Without that variable, the two storage checks are skipped.
- Frontend production build passed; the existing LiveKit bundle-size and dependency annotation warnings remain.
- `node --test tests/unsaved-guard.test.mjs` passed.
- `git diff --check HEAD` passed.
- Browser checks used the current built frontend and backend, synthetic citizens, mock authentication and disposable Postgres/pgvector. External AI and messaging calls were disabled. Embeddings were deterministic test vectors, so these checks establish storage and UI behavior, not semantic retrieval quality.

| Flow | Observed result |
| --- | --- |
| Citizens | 20-row first page and 5-row second page; name search; filtered count; profile save; corrected name and prefill agree |
| Services | Example-answer edit saved; sidebar navigation prompts; Cancel retains edits; confirmed leave navigates |
| Forms | Draft metadata saved; publish and take offline succeeded; drawer Close and footer controls fit desktop and phone |
| Knowledge base | Replacing the same document updates its text; search finds it; inspect and remove work; re-index reports 12 built-in documents |
| Front desk | Call next selects the first waiting token and updates the waiting count |
| Overview | Attention counts reflect the synthetic requests and queue |
| Layout | Checked at 1280-pixel desktop and 390-pixel phone widths; the inspected pages do not overflow the viewport; tables can scroll within their containers |

## Remaining verification

- Production Neon data, real Neon Auth login, live Gemini translation/PDF analysis and semantic answer quality were not tested.
- Real phone calls, microphone/speech providers, avatar calls and WhatsApp delivery were not tested.
- Official service rules, SAMPLE offices/documents and department deadlines still need office confirmation.
- **Re-index all restores removed built-in documents**, as its confirmation states. Deploying the changed chunking rules can also re-embed retained built-in documents at startup when Postgres and Gemini are configured.

These checks preceded integration with newer main-branch changes. Existing application containers were not rebuilt or restarted during verification. The temporary browser tab, test server and database container were removed after checking.

## PR integration follow-up

- Resolved the grievance branch against current main, preserving phone lookup and manual identity verification: 154 offline backend tests and frontend build passed.
- Integrated the AWS branch's WhatsApp pairing page with the grievance menu, then integrated both branches into the dashboard. The pairing browser check covers QR display, failure recovery and connected state using mocked responses. Deployment rollback/startup checks passed without AWS access.
- Fixed profiles with missing mobile numbers showing unrelated citizens as household members. The new regression failed before the fix and passes afterward.
- The combined dashboard passed 171 offline backend tests (the two optional pgvector tests were skipped), the frontend build, unsaved-navigation test and WhatsApp pairing browser check. Frontend tests now run during Docker/CI builds.
- Both optional pgvector storage tests also passed separately against a disposable local database after branch integration.
- AWS PR #18 was merged separately while this work was in progress. Updated grievance PR #14 and dashboard PR #19 against that main commit, preserving the tested combined code. Merge #14 using **Create a merge commit**, then #19; squashing #14 recreates conflicts in the shared dashboard files. Alternatively, #19 already includes #14's changes. No PR was merged and no deployment was initiated by this pass.
