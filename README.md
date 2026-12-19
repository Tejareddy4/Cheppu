# Cheppu · చెప్పు

**Speak your problem. Cheppu takes it to the right office.**

Cheppu (Telugu for "tell me") is an open-source, voice-first assistant for villagers. People call a phone line, talk to a kiosk or message on WhatsApp in their own language. Cheppu asks only what is missing, reads the details back, writes a proper letter or fills the official form, routes it to the right department and gives a reference number to track it. Offices get a grievance desk with departments, officers, due dates and a "Is it really fixed?" check with the citizen.

Built by **Team Slash** (Teja and Jagadeeswar) for the **India Runs on Voice** hackathon by Scaler and Wispr Flow, December 2026.

- **Demo video (5 min):** <https://youtu.be/dlDbZufvj4E>
- **Live demo:** <https://cheppu.tejareddy.fun> (kiosk at `/kiosk`, demo data only)
- **Demo helpline:** +91 79658 63004
- **License:** [MIT](LICENSE) · **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md)

### What it does

| Step | What happens |
| --- | --- |
| Listen | Phone in Telugu, Hindi or English (Sarvam Saaras + Bulbul); website and kiosk in 11 Indian languages (Gemini Live for six of them); or WhatsApp |
| Understand | A LangGraph planner with classifier, extractor, confirmer, question and drafter agents |
| Confirm | One question at a time, then a read-back before anything is written |
| Act | PDF letter or filled official form, routed to the right department, with a CH reference |
| Follow up | Case stages, 21-day due dates, and a WhatsApp "Is the problem really fixed?" check |
| Stay safe | Danger first (tells the caller to call 112 and marks the case urgent), identity numbers masked |

Every AI step has a fallback: Gemini, Sarvam, OpenAI and Claude are tried in turn where configured, and when no model is available Cheppu still answers from the office's saved records where they cover the question, as described in [FALLBACKS.md](FALLBACKS.md) (`MOCK_MODE` runs with no keys at all).

---

## About this repository

Cheppu is a voice-first letter writer for rural citizens. Pick one of 11 Indian languages, explain the problem aloud, answer a few questions, and get a PDF letter in that language.
It confirms important details before drafting and provides the suggested office and document checklist.

The public portal includes an illustrated start page, a step-by-step guide and a text/voice chat assistant. See [provider fallback and troubleshooting](FALLBACKS.md) for the current provider order, setup and validation limits.

See the [user-flow review](docs/user-flows/README.md) for the citizen and staff walkthrough, 89 screenshots, PDF guide, reproduction scripts and remaining live-service checks.

See the [multilingual assistant guide](ASSISTANT.md) for separate staff/citizen APIs, voice chat, page actions and highlighted information, with an [11-step screenshot walkthrough](docs/assistant-review/README.md).

Use [Live conversation](LIVE_CONVERSATION.md) for automatic listen–answer–listen turns without pressing Send. The [economical Docker setup](deploy/economy/README.md) runs the app in one container, with an optional HTTPS proxy.

Visitors can call **+91 79658 63004** from the homepage or `/contact`, or request a callback with their number, issue, chosen language and consent. Staff see requests in **Admin → Calls → Callback requests**, where they can dial the citizen and record progress or a resolution. Each new request is queued for a call the moment it arrives, with no approval step; Cheppu phones the citizen between 9 am and 8 pm IST, ahead of campaign calls. A request waits for staff only when outbound calling is not set up or the person asked not to be called. Change the public phone and optional calling hours in **Admin → Settings**, or with `PUBLIC_SUPPORT_PHONE` and `PUBLIC_SUPPORT_HOURS`.

## How it works

Gemini Live (`gemini-3.8-live`) can act as the ear and mouth for a live conversation. It has one tool, `cheppu_turn`, and sends what it hears to the app.
The LangGraph planner and its classifier, extractor, confirmer, question and drafter agents own the conversation state and are the single source of truth.

```text
 You speak
    │
    ▼
 Gemini Live ── cheppu_turn ──► LangGraph planner + agents
    ▲                                   │
    └──────── spoken reply ◄────────────┘
                    │
                    ▼
                Letter PDF

 Live unavailable or disabled ──► HTTP flow: Gemini STT → planner → Gemini LLM/TTS
                                      (Sarvam/Anthropic can be used instead; browser speech is last resort)
```

The HTTP voice flow tries Sarvam, Gemini and OpenAI for speech. Text tasks try Gemini, Sarvam, OpenAI and Claude, with the same response validation for every provider. Only configured providers are tried; failures cool down before retrying. Existing local rules, templates, word search and browser speech provide the final fallback where supported. If provider keys are unavailable, `MOCK_MODE` is automatic. See [FALLBACKS.md](FALLBACKS.md) for capabilities that cannot safely substitute another provider.

Gemini limits are per project, model and usage tier. Check the project's current RPM, TPM and RPD in [Google AI Studio](https://aistudio.google.com/rate-limit?timeRange=last-28-days); the published limits can change. `GEMINI_TEXT_MODEL`, `GEMINI_DRAFT_MODEL`, `GEMINI_STT_MODEL`, `GEMINI_TTS_MODEL` and `GEMINI_LIVE_MODEL` can be set in `.env` after checking model availability for that project. The Live Transcribe and Live Translate models serve specialized speech tasks and are not used for Cheppu's conversation agent. Daily quotas reset at midnight Pacific time.

Gemini Live currently starts for Telugu, Hindi, Tamil, Kannada, Malayalam and English. Other supported languages use the HTTP voice flow.

## Run

```bash
cp .env.example .env
# Add GEMINI_API_KEY to .env for Gemini Live and Gemini HTTP services.
docker compose up --build
```

Open <http://localhost:8741> for the public homepage: an intro, the office's government forms grouped by office, and upcoming/past meetings. The voice-first assistant lives at <http://localhost:8741/kiosk>. `SARVAM_API_KEY` and `ANTHROPIC_API_KEY` are optional. Set `MOCK_MODE=true` to force mock mode.

### Shared demo device

The `/kiosk` voice flow opens at language selection on every page load. It clears the previous visitor's saved session and language and asks the backend to delete that conversation. During a conversation, the **+ New** button at the top left does the same immediately. Use it before handing the device to the next person; it does not clear unrelated browser data.

The public website has a first-visit language popup and a header dropdown for Telugu, Tamil, Kannada, Malayalam, Hindi, Bengali, Marathi, Gujarati, Punjabi, Odia and English. An explicit choice is remembered on that browser; dismissing the popup does not save a preference. Public navigation, help, chat and speech controls use the chosen language. Office-published content without a translation retains its original wording. Portal translations are bundled locally in `frontend/src/siteTranslations.json`; displaying them needs no AI request.

### Local development without Docker

In one terminal:

```bash
cd backend
python -m venv .venv
# Activate it: Windows: .venv\Scripts\Activate.ps1 | macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
uvicorn app.main:app --reload --port 8741
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5741> for the homepage; the voice assistant is at <http://localhost:5741/kiosk>. The Vite server proxies `/api` to `http://localhost:8741`; set `VITE_API_TARGET` to change it. Add `?debug=1` to show the debug panel. Add `?live=0` to disable Gemini Live and use HTTP voice.

## Tests

```bash
cd backend
pip install -r voice-requirements.txt  # includes requirements.txt, plus livekit-agents and google-genai for the voice worker tests
python -m pytest -q
```

The pgvector storage checks also run when `TEST_RAG_DATABASE_URL` points to a disposable Postgres database with pgvector installed. They use a temporary schema and verify replacement, retrieval, deletion, and rollback after a failed document write. Without that variable, those two checks are skipped. The normal suite uses temporary SQLite data.

From `backend/`, `python -m app.tests.bot_score` holds scripted conversations and scores the bot from 0 to 10 in ten areas; add `--url URL` to score a running server. The test suite fails if any area is 8 or lower. It tests words, not voices or accents.

From `frontend/`, run `npm test` and `npm run build` to check unsaved-navigation handling and the bundle. The Docker build runs both, including in GitHub CI.

With Docker running and `GEMINI_API_KEY` configured, run the live voice end-to-end script (replace the example utterances with the lines you want to try):

```bash
docker compose exec -T app python scripts/live_e2e.py te-IN "మా అమ్మకు పెన్షన్ రావడం లేదు" "అవును" "నా పేరు రాములు"
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | App and provider status |
| POST | `/api/session` | Start a conversation; optional JSON `{ "lang": "te-IN" }` |
| GET | `/api/session/{id}` | Resume and get current conversation state |
| POST | `/api/session/{id}/text` | Submit text, silence, or an explicit language-switch event |
| POST | `/api/session/{id}/audio` | Submit recorded audio for transcription |
| POST | `/api/session/{id}/live` | Mint Gemini Live connection details for the session |
| GET | `/api/session/{id}/transcript` | Read the session transcript and confirmed fields |
| GET | `/api/session/{id}/letter.pdf` | Get the drafted PDF (409 until it is ready) |
| POST | `/api/session/{id}/ask` | Answer a document/office question from the RAG documents, then repeat the pending question |
| GET | `/api/session/{id}/submission` | Submission rows and WhatsApp status for the session |
| DELETE | `/api/session/{id}` | Delete the session, its submissions and its PDF |
| POST | `/api/agent/turn` | Phone agent: one caller utterance → next thing to say (header `X-Agent-Token`) |
| POST | `/api/agent/ask` | Phone agent: answer a document/office question (header `X-Agent-Token`) |

## Backend: submission, WhatsApp, RAG, phone line

- **Speaking pace by age.** Gemini Live guesses an age band from the voice (`young` 18–35, `adult` 36–59, `senior` 60+) in each `cheppu_turn` call. Every reply carries a pace instruction: seniors get slow, clear speech with pauses. The HTTP flow gets the same guess from Gemini STT and passes it to TTS. A voice guess can be wrong.
- **Three AI providers back each other up.** Text: Gemini, OpenAI, Sarvam. Speech: Sarvam, Gemini, OpenAI. A provider that fails hands over at once. One that is slow gets a backup started beside it and the first good answer wins (`PATIENCE` in `app/config.py`). With all three down, word rules and the browser's own voice keep the request going. Photos, PDF forms and knowledge base search use Gemini only.
- **The problem comes first.** Cheppu picks up every fact in the first sentence, reads them back once and does not ask for them again. "I don't know" is a valid answer to an eligibility question: it never counts against the person, and the office checks it.
- **Mobile number by voice.** After the questions about the problem, Cheppu asks for a 10-digit mobile number and reads it back digit by digit to confirm. At the kiosk, saved household details load only when the name matches too. Saying "no" skips WhatsApp and the saved profile.
- **Households.** Up to 4 people are saved per mobile number (`members` table). After the number is confirmed, Cheppu reads out the saved names and asks who is applying, or offers "new person". The person's details are then filled in, and the citizen only confirms them. Name, address and other fields marked *Profile* are saved after each completed form.
- **Backend copy.** Every completed form is stored once in `submissions`, with the filled PDF, the mobile number and the household member. A kiosk reset keeps it; only the spoken "delete my data" removes it.
- **Submission.** When the letter is done, one row is written to `submissions` (Neon Postgres when `DATABASE_URL` is set, else SQLite) with the fields, letter, office and channel (`web` or `phone`).
- **WhatsApp.** If `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_ID` are set, the PDF is sent with the Meta WhatsApp Cloud API. It goes to the citizen, plus `WHATSAPP_OFFICE_TO` if set. Business-initiated messages must use an approved template: create `cheppu_letter` with a **Document** header and one body variable `{{1}}` (the request title). The status is stored in `submissions.whatsapp_status`.
- **Print by voice.** After the letter is done, saying "print" (in any supported language) opens the print dialog; the Print button still works.
- **RAG.** Put official checklists and circulars as `.md`/`.txt` files in `backend/app/data/policies/`, then run `python scripts/ingest_docs.py` from `backend/`. It embeds them with Gemini (`gemini-embedding-001`, 768 dimensions) into Neon pgvector, along with each request type's office and document checklist. In Gemini Live, a question such as "which documents do I need?" calls the `cheppu_ask` tool. Cheppu answers only from those documents, then repeats the pending question.
- **Phone line (Sarvam).** Full setup (agent prompt, tools, webhooks): [backend/phone-agent.md](backend/phone-agent.md). Short version: set `AGENT_TOKEN`, deploy the backend on HTTPS, and give the Sarvam voice agent two tools. `cheppu_turn` POSTs `{call_id, text, lang, caller}` to `/api/agent/turn`. `cheppu_ask` POSTs `{question, lang}` to `/api/agent/ask`. Both send header `X-Agent-Token`. The agent speaks each returned `say` text word for word, using the returned `pace`. The caller's number is offered as the WhatsApp number and confirmed by voice.

### Grievance office

Every request becomes a case in `/admin/submissions`: a department (picked from the words of the problem, forwarded by an officer when wrong), an officer, a priority, a due date, checks (valid mobile, every question answered, problem described, eligibility, no duplicate) and a history. Rejecting needs a reason; closing needs a note of what was done. Departments, their officers, days to solve and words are edited in `/admin/settings`. The default of 21 days is the CPGRAMS limit. Cheppu phones the citizen when a request is received and when it is rejected, and WhatsApp carries the same: the office to contact and, for a rejection, the reason, the documents to bring and the link to fill the form again. Calls need the outbound calling settings; see [backend/phone-agent.md](backend/phone-agent.md).

The questions, office and documents of a service are edited in `/admin/services`; the originals stay in `backend/app/data/services/<key>`. New wording is translated into all 11 languages, which needs a Gemini key.

Mobile numbers are stored as 10 digits however they are typed or spoken. `/track` with mobile and reference shows the progress; with the mobile alone, only dates and statuses.

### People who could not apply, and campaigns

- **What they came for.** Each citizen profile in `/admin/citizens` lists every form the person came for, whether they applied, and if not, the reason and what is missing.
- **Automatic campaigns.** Cheppu looks again every 6 hours, and when a limit or a document list changes. People who could not apply before and can now (old enough, limit raised, document no longer needed) are put in a **draft** campaign, with a message for each person that says what is still missing. When a limit was changed in their favour, the message names the new rule and the old limit, the documents and the portal link. Each person also gets this as one WhatsApp message in Telugu, Hindi or English (English for other languages), sent through the linked Evolution line between 9 am and 8 pm, about one every 15 seconds, while the campaign runs; Meta's API is not used because it needs an approved template. Nobody is called or messaged until an admin starts it. *Find people who can apply now* does the same at once.
- **New limits from documents.** When a notice is saved or a document is added to the knowledge base, the AI model lists the eligibility limits it changes, with the sentence that says so. An admin applies or ignores each one.
- **Creating a campaign.** Describe it in a few words and the AI model fills in the form. Choose who to call by group (village, service, application status), by what they came for, or one citizen at a time. Numbers are not typed or uploaded.

### WhatsApp (Evolution API)

The server address, key and instance can be set in `/admin/settings`, which also shows the QR code to link a phone; saved values override `.env`.

Citizens can also chat with Cheppu on WhatsApp (text or voice notes) through a self-hosted [Evolution API](https://github.com/EvolutionAPI/evolution-api): a linked WhatsApp Web session, no Meta templates. It is unofficial, so use it for pilots; the number can be banned for bulk messaging.

1. Set `EVOLUTION_API_URL=http://127.0.0.1:8090`, `EVOLUTION_API_KEY` (any long random string), `WHATSAPP_WEBHOOK_SECRET`, and `WHATSAPP_WEBHOOK_URL` (a public URL of this backend ending in `/api/whatsapp/webhook`; use a tunnel in dev, and `http://app:8741/api/whatsapp/webhook` when both run in this compose file).
2. `docker compose --profile whatsapp up -d evolution`
3. As an admin, `POST /api/whatsapp/connection/link` (Bearer token as for `/admin`). It creates the instance, registers the webhook and returns `qr` (base64 image) or `pairing_code`. Scan it in WhatsApp > Linked devices. `GET /api/whatsapp/connection` shows the state; `POST .../connection/logout` unlinks.
4. Message the linked number. Replies with options are numbered ("1", "2" pick one); "restart" / "new" starts over. When Evolution is enabled, finished letters are also delivered through it instead of the Meta Cloud API.

Gemini Live has no unlimited tier: limits are per project and model (see AI Studio). Use a paid key for real users.

## Front desk

The admin page has a **Front desk** tab (`/admin/desk`) for staff at the office counter. It uses the same sign-in as admin.

- **Tokens.** Each citizen at the counter gets a daily token (`A-01`, `A-02`, …) as a walk-in, or from a finished letter found by mobile number. A token moves from *waiting* to *called* to *served*, or to *no-show*. A no-show can be put back in the queue. **Send to…** hands a token to another office, where it waits again.
- **Alerts.** These show tokens waiting 30 minutes or more, and today's letters that WhatsApp could not deliver.
- **Voice commands.** Speak (Chrome/Edge speech recognition) or type, for example "call next", "A-7 served", "A-7 no-show", "send A-7 to Tahsildar", "new token for Ramulu 9876543210" or "find 9876543210". Local rules read the command first; the configured LLM is tried only when they miss. A command that changes data is read back and runs only after **Yes**. It expires after 5 minutes and runs only once. When a name matches several tokens, the desk picks one.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/desk/queue` | Today's tokens and counts; optional `day`, `status` |
| POST | `/api/desk/queue/walk-in` | New token: `{name, mobile}` or `{submission_key}` |
| POST | `/api/desk/queue/call-next` | Call the first waiting token |
| POST | `/api/desk/queue/{token}/status` | `{status: called \| served \| no_show \| waiting}` |
| POST | `/api/desk/queue/{token}/handoff` | `{office}`: send the token to another office |
| GET | `/api/desk/citizens/{mobile}` | Household, letters and today's tokens for a mobile number |
| GET | `/api/desk/alerts` | Long waits and failed WhatsApp deliveries |
| POST | `/api/desk/voice/resolve` | `{transcript, context: {token}}` → navigate, confirm, disambiguate or reject |
| POST | `/api/desk/voice/{id}/confirm` | Run a resolved command once; `Idempotency-Key` makes a retry return the same result |

## Admin: PDF form templates

Open `http://localhost:8741/admin`. Sign-in uses Neon Auth: set `NEON_AUTH_URL` (the branch's Neon Auth base URL) and `ADMIN_EMAILS` (comma-separated) in `.env`. Create an account with an email from `ADMIN_EMAILS`, then enter the code that is emailed to you. Other accounts are refused.

1. **Upload a PDF form.** Gemini reads each page and lists the fields to fill, with a spoken question for each and where it sits on the page. Fields from a fillable PDF use the PDF's own boxes. Aadhaar, bank, signature and photo fields are left out.
2. **Check the fields.** Edit labels and questions, change the kind, tick *Profile* for details to remember per person, or remove a field. The mobile number is always the first field.
3. **Preview filled** shows the PDF filled with each field's example. This lets you check where values land.
4. **Save and go live.** The questions are translated into all 11 languages. Citizens can then ask for the form by voice. At the end, the printed or WhatsApp PDF is the uploaded form, filled in.

The admin pages include:

- **Overview:** requests past their due date, unassigned requests, people waiting at the counter, and unanswered questions, followed by submission and AI-usage charts.
- **Front desk:** now serving, searchable queue, walk-in tokens, office handoffs, voice commands and alerts.
- **Services:** choose a built-in service, then edit eligibility limits, questions, or office and document details. Unsaved edits warn before sidebar navigation.
- **Meetings:** add a meeting (name, description, date, time) with numbered agenda rows, and view or remove it. Each meeting is also indexed into the knowledge base as a notice, so citizens can ask about it by voice; removing it removes the document. Citizens can send a question for an upcoming meeting from `/meetings` or by phone; *View* lists them, the most asked first.
- **Calls:** call numbers, questions to answer, and the conversations themselves with phone and ID numbers taken out.
- **Forms:** search live and draft PDF templates, edit questions in a side panel, preview, publish or take a form offline.
- **Grievances:** completed requests with checks, routing, assignments, decisions, history and PDFs.
- **Citizens:** saved people and unsaved applicants, with search, status filters and pagination. Open a profile to see the next step for that person, their applications, and to correct saved details; changing the name also corrects the next form's prefilled name.
- **Knowledge base:** add documents (PDF with a text layer, `.md`, `.txt`, or pasted text), search, inspect or remove them. Retrieval combines keyword and vector search; the question tester shows which passages were used. Document replacement saves the searchable pieces and original text in one transaction. **Re-index all** also restores removed built-in documents; it reports any documents that could not be indexed.
- **AI models:**
  - Choose the model for each job (answers, letters and form reading, speech to text, text to speech, live voice, embeddings, Claude). A comma-separated list is a fallback chain.
  - Replace API keys (Gemini, Claude, Sarvam; OpenAI is stored for later).
  - Set prices per 1M tokens so the Overview can show cost.
  - Changes apply without a restart. They are saved in the `settings` table and override `.env`.

**Knowledge base API.** Create a key on the AI models page. Other AI models and agents can then search the knowledge base:

```bash
curl -X POST http://localhost:8741/api/agent/kb/search -H "X-API-Key: <key>" -H "Content-Type: application/json" \
  -d '{"query": "documents for old age pension", "k": 4, "answer": true, "lang": "en-IN"}'
# {"hits": [{"source": "...", "text": "...", "score": 0.82}], "answer": "..."}
```

## Services, eligibility and notices

Every service has its own folder in `backend/app/data/services/<service>/`:

- `service.json`: office, documents, the fields Cheppu asks for, and the order on the website.
- `text.json`: title, questions and keywords per language. A missing language falls back to English.
- `eligibility.json` (optional): the questions asked **before** applying, the limits (age, income, land), the rules,
  and the government orders they come from.
- `forms/*.pdf` (optional): the official blank forms.

The website (`/services/<service>`), the kiosk, the phone line and WhatsApp all use the same eligibility questions.
Someone who does not match hears the reason and can still apply, because the office decides; the admin then sees
"Applied anyway". Admins change limits in `/admin/services`, without a deploy.

Notices (notifications, government orders, grievance routes) start from `backend/app/data/notices.json` and are edited
in `/admin/notices`. They show at `/notices`, and go into the knowledge base so people can ask about them by voice.

Entries marked `(SAMPLE - verify before use)` must be confirmed by the office.

## Form agent: PDFs in the service folders

Drop government PDF forms (any language) into `backend/app/data/services/<service>/forms/`. The form agent reads each new PDF once with
Gemini — field names, where each blank sits on the page, and keywords in all 11 languages — and keeps it in the
same store the admin templates use (`fmt_<file-hash>` ids, also registered as voice request types). The page at
`http://localhost:8741/forms` walks a citizen through it:

1. **Describe the problem** in any language → Gemini picks the best-matching form (keyword fallback when no key).
2. **Fill the listed fields** — labels show in the chosen language with English hints.
3. **Fill the PDF & download** — each answer lands in its exact blank (fillable-PDF boxes or drawn overlay, so
   Indic script shapes correctly); fields left empty stay blank for hand-filling at the office.

Indexing also runs at startup (`FORMS_AUTOSCAN`, set `FORMS_DIR` to move the folder). Re-scans are cheap: a PDF
is only re-read when its contents change. **Admin-uploaded templates** (in `/admin` → Forms) land in the same
catalog: once the admin reviews the fields and switches the form on, citizens can reach it from `/forms` too.

```bash
curl -X POST localhost:8741/api/forms/scan -H "Authorization: Bearer <admin token>"   # index new PDFs
curl -X POST localhost:8741/api/forms/match -H "Content-Type: application/json" \
  -d '{"problem": "అమ్మకు పెన్షన్ రావడం లేదు", "lang": "te-IN"}'            # problem -> form + fields
# store the problem + answers as a JSON record (submissions table, channel "forms")
curl -X POST localhost:8741/api/forms/save -H "Content-Type: application/json" \
  -d '{"problem": "అమ్మకు పెన్షన్ రావడం లేదు", "form_id": "fmt_…", "values": {"applicant_name": "రాము"}}'
# fill the PDF FROM the saved record (edited values update the same record)
curl -X POST localhost:8741/api/forms/fill -H "Content-Type: application/json" \
  -d '{"record_id": "frm_…"}' -o filled.pdf
# admin only: saved answers carry names and mobile numbers
curl localhost:8741/api/forms/records -H "Authorization: Bearer <admin token>"         # newest first
curl localhost:8741/api/forms/records/frm_…/pdf -H "Authorization: Bearer <admin token>" -o filled.pdf               # the stored filled PDF
```


Only a hash of the key is stored. `X-Agent-Token: AGENT_TOKEN` also works. Every Gemini and Claude call is logged in `ai_calls` for the usage analytics; each Gemini Live session counts as one call.

## Conversation

See [successful journeys and recovery paths](docs/experience-improvements.md) for the current retrieval, continuous voice, meeting and WhatsApp experience, including [message template examples](backend/whatsapp-templates.md).

The planner guides the user through: **DESCRIBE → CONFIRM_TYPE → COLLECT → CONFIRM_VALUE → SUMMARY → DRAFT → REVIEW → DONE**. It asks for missing details, confirms names and places, then reads back the draft for review.

Voice commands work during the conversation: repeat the last prompt, go back one step, restart, stop, or delete my data. The available phrases are translated for each language.

The language chosen at the start is used for the conversation and letter. It is not auto-switched based on speech. The app has an explicit language switch control; the resulting letter stays in the selected conversation language.

## Privacy

- Aadhaar, bank account and OTP-like numbers are redacted before transcript text is stored. Do not treat this as a substitute for avoiding sensitive information.
- Audio is processed in memory and is not stored by the app. A text transcript is saved with the session and deleted when the session is deleted.
- A copy of each website, kiosk, help line and campaign conversation is kept for the office, with phone and ID numbers taken out. It stays after a kiosk reset. Names and other details said aloud can still be in it.
- For each visit with a confirmed mobile number, Cheppu also keeps which form the person came for, the answers to the eligibility questions, and why they could not finish. People are asked whether they want to be told when they can apply.
- "Delete my data" removes the conversation copy, the visit record and the submissions of that session.
- With `DATA_KEY` set, answers, letters (the saved PDF too), saved details and conversations are encrypted in the database. Names and mobile numbers stay readable, because rows are found by them. Rows saved earlier are encrypted the next time they are saved. If the key is lost, the encrypted rows cannot be recovered. The admin chat assistant keeps its own search copy of each request (name, mobile, village, mandal, status), which is not encrypted. A deleted request leaves that copy at the assistant's next sync.
- When WhatsApp cannot deliver the PDF, a text with a signed link to the letter is sent instead. The link works for 7 days, for anyone who has it.
- Gemini's free tier may use submitted data for model training. Use a paid API key before real people use the service.

## Data you can edit

- `backend/app/data/services/` — one folder per service: what it collects, who can apply, and its forms.
- `backend/app/data/villages.json` — village names and their mandal/district mappings.
- `backend/app/data/i18n.json` — translations, prompts, command phrases, office names and document checklists.

Office and document values are SAMPLE data. Verify them before real use.

## Demo script: Telugu pension request

1. Choose **తెలుగు** and tap the microphone to begin.
2. Say: “మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ రావడం లేదు.”
3. Confirm that the app understood the pension problem: “అవును.”
4. Give the applicant's name, then confirm it when repeated.
5. Give the beneficiary's name, then confirm it.
6. Say a village name; when the app repeats it, correct it aloud: “కాదు, సీతారాంపురం.”
7. Confirm the suggested mandal and district, then confirm the summary.
8. Listen to the letter readback; say it is fine, or ask to change a detail.
9. Download, print or share the generated PDF and review the office and document checklist.

## Built with

Claude Code (multi-agent), Codex CLI, and dictated with Wispr Flow.

## Live video officer (optional)

Cheppu can show a live, photo-real officer instead of the SVG avatar: her lips, eyes, head and hands move with every reply, in any language Cheppu speaks. Cheppu still does all the listening, thinking and speaking; [LemonSlice](https://lemonslice.com) only renders her from Cheppu's reply audio, and LiveKit carries her video to the browser.

```mermaid
flowchart LR
  R[Reply audio: Gemini Live PCM or Sarvam/Gemini TTS] --> O[avatar/liveOfficer.js]
  O -->|PCM16 24 kHz over WebSocket| L[LemonSlice]
  L -->|video + in-sync voice| K[LiveKit room]
  K --> V[LiveOfficer.jsx]
  X[No keys or any failure] -.-> S[SVG avatar]
```

Setup:
1. LemonSlice: create an avatar from a front-facing officer photo framed head to waist with hands visible (Starter plan or above). Copy its id and an API key.
2. LiveKit Cloud (free plan): copy the project URL, API key and secret.
3. Set `LEMONSLICE_API_KEY`, `LEMONSLICE_AGENT_ID` (or `LEMONSLICE_IMAGE_URL`), `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` in `.env` and on the host, then restart.

She connects on the first tap, and after 90 s of silence she disconnects to save minutes (idle time is billed); the next tap brings her back. With any key missing, or if a session fails, the SVG avatar is used. Add `?avatar=svg` to the URL to force the SVG avatar.


## License

Cheppu is released under the [MIT License](LICENSE). Government forms, scheme rules and office details in the demo data come from public sources named on each service page; check them with the office before relying on them.
