# Multilingual office and citizen assistants

The staff assistant now opens from **Cheppu · Assistant** in the admin sidebar. It uses a chat panel with message bubbles, page buttons, a language selector, microphone input and optional spoken replies. The citizen assistant keeps its public entry point and now supports the same navigation actions.

See the [illustrated walkthrough](docs/assistant-review/README.md) and [PDF guide](docs/assistant-review/assistant-guide.pdf). This is an addition to the [complete portal walkthrough](docs/user-flows/README.md), whose screenshots describe its own earlier baseline.

## What to try

1. Open the staff assistant and ask **What are the income certificate eligibility rules?** It answers from the office's configured service description and offers the relevant page.
2. Ask **Which documents do I need?** The conversation retains the named service. Select the Documents button to open the correct service tab, scroll to it and highlight it.
3. Ask **Show pension eligibility** to open that section directly. Unsaved service edits still require the existing leave-or-cancel decision.
4. Select Telugu and ask **ఆదాయ ధృవీకరణ అర్హత** or Hindi and ask **आय प्रमाणपत्र की पात्रता**. The request and reply use the selected language. Use the microphone, check its transcription, then send; use Listen or Read replies aloud for playback.
5. On the public website, ask **Show income certificate documents**, then **Open its sources**. These actions stay on public pages.
6. Ask **Show income tax eligibility**. The assistant explains that income tax and an income certificate differ and offers a choice. It does not invent a tax service or silently redirect to a certificate.

English, Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia and Punjabi are selectable. Assistant controls and configured service responses support these languages. Office-published content may retain its original wording where no translation exists. This change does not translate the entire admin application. Free-form understanding depends on the configured text model; the local fallback provides published service information, recognized destinations and a clearly labeled records overview.

## Separate agents, reusable clients

| Surface | Capability catalogue | Chat endpoint | Access and information |
|---|---|---|---|
| Citizen | `GET /api/assistant` | `POST /api/assistant/chat` | Public office information and public destinations only |
| Staff | `GET /api/admin/assistant` | `POST /api/admin/assistant/chat` | Existing admin authentication; private office records and staff destinations |

`POST /api/ask` and `POST /api/admin/chat` remain compatible aliases. The current citizen UI still uses `/api/ask`, including conversation-quality capture and deletion. Staff requests use the separate admin endpoint. The services remain `phone_lookup` for public answers and `admin_chat` for staff answers; shared navigation and speech components do not grant public clients staff access. They run in the existing backend, not separate deployments.

Both endpoints accept the common fields below. History contains at most four completed turns. Questions are limited to 600 characters, prior answers to 4,000, and page context to 240. Public requests additionally support `conversation_id` and `input_mode`.

```json
{
  "question": "Show income certificate documents",
  "lang": "en-IN",
  "history": [],
  "page": "/admin/services?s=income_certificate"
}
```

The common response fields are `answer`, `lang`, `actions` and `navigation`. For example, the staff response includes:

```json
{
  "lang": "en-IN",
  "actions": [{
    "id": "service:income_certificate:documents",
    "kind": "navigate",
    "label": "Income certificate · Documents",
    "href": "/admin/services?s=income_certificate#service-documents"
  }],
  "navigation": "service:income_certificate:documents"
}
```

The example omits `answer` and agent-specific metadata. Clients render up to three buttons. A non-null `navigation` matches an action ID and means the user explicitly requested an unambiguous destination. Informational, ambiguous and negated requests offer choices instead. Models can suggest catalogue IDs but cannot request automatic navigation. Server and client both validate destinations; URLs, API writes and arbitrary selectors supplied by a model are never executed. The only section targets are eligibility, documents and sources. Dynamic PDF forms use the Forms page rather than nonexistent built-in service pages.

The page context helps resolve follow-ups when no service was named in recent conversation. An explicit page request takes precedence, and a named conversation service takes precedence over the currently visible service. Staff chat history stays in the signed-in component's memory and clears on sign-out/reload; it is no longer persisted in shared browser storage. Citizen conversation-quality behavior remains unchanged.

## Voice and response time

The assistant uses the existing speech module: configured server speech providers, with supported browser recognition/playback as fallback. The selected locale is passed to both input and playback, and each reply retains its own language. Closing the panel, cancelling or changing language aborts pending requests and suppresses late replies or navigation. Microphone denial leaves typing available. No raw audio is added to conversation history.

Known service answers and explicit page navigation take a deterministic path without a model request. Staff record indexing now runs in a background worker, with at most one refresh start per five minutes per process, instead of synchronously embedding records before a reply. SQL counts are fetched when answering. The private vector index can lag; staff must use the record page to confirm current individual status. Worker failures retain the existing fallback and are logged.

No production end-to-end latency or Neon-versus-AWS improvement is claimed by these local checks. The existing [quality review](CONVERSATION_QUALITY.md) covers retrieval evaluation and measured timing fields. Provider audio, model generation, network and database timings must be measured separately before deciding on a database migration.

## Verification and reproduction

Local validation on 13 December 2026:

| Check | Result |
|---|---|
| Complete backend suite | 469 passed, 4 environment-dependent checks skipped |
| Frontend unit tests | 44 passed |
| Production frontend build | Passed; existing dependency annotation and large-bundle warnings remain |
| Assistant browser test, fixture mode | Passed, including delayed modal closure and repeated destination focus |
| Assistant browser test, local API mode | Passed; 11 screenshots captured |
| Existing portal browser regression | Passed |
| Walkthrough PDF | 12 pages, extracted text on every page; representative page visually inspected |

The browser test covers staff and citizen navigation, follow-up context, selected language, Telugu playback wiring, Hindi transcription wiring, all 11 mobile layouts, highlighted/focused sections, unsaved edits, denial recovery, API errors, cancellation, tax clarification and staff authentication boundaries. Speech is synthetic: this verifies integration behavior, not accent recognition, speaker quality or a real provider's response time.

```powershell
# Terminal 1, repository root: isolated SQLite, synthetic records, no provider keys
python scripts/flow_review/serve.py

# Terminal 2
python frontend/tests/assistant-browser.py http://127.0.0.1:8765 --live
python frontend/tests/portal-browser.py http://127.0.0.1:8765
python scripts/flow_review/build_assistant.py
```

Build the frontend first (`npm run build` in `frontend/`). The review server deliberately substitutes a local staff sign-in and binds only to loopback. Do not deploy it. The default browser-test mode mocks staff APIs and speech, exercises real public routes, and writes its captures in a separate `fixtures/` directory; CI runs this mode against the packaged app. `--live` exercises actual assistant APIs against the disposable review server and produces the documented screenshots.

Backend tests cover role boundaries, input bounds, invalid model targets, native service titles, tax clarification, follow-up precedence, localized fallback and asynchronous index refresh. Run `python -m pytest -q` in `backend/` and `npm test` in `frontend/`. Live multilingual quality and the earlier 90% answer-quality target still need a reviewed representative evaluation set; passing software tests does not establish 90% conversational accuracy or guarantee every source fact.
