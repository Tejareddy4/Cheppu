# Cheppu public website — technical documentation

This document describes the citizen-facing website: the public portal (`/`), the kiosk voice
assistant (`/kiosk`), the official-forms pages (`/forms`), request tracking (`/track`) and the
site chat helper. Every route, endpoint and number below is read from the code as of
December 2026.

Out of scope: the admin console (`/admin`), the phone helpline's server side, the WhatsApp
connection internals, and campaign jobs. The kiosk and the site share one codebase, so their
common parts are described once.

---

## 1. How the website is put together

One React application (React 18 + Vite) split into three independently loaded zones:

| Zone | Entry | Loaded when | Notes |
|---|---|---|---|
| Public site | `src/Site.jsx` | any path except `/kiosk`, `/admin` | all public pages |
| Kiosk | `src/App.jsx` | `/kiosk…` | full-screen voice assistant |
| Admin | `src/Admin.jsx` | `/admin…` | out of scope here |

- **Routing** (`src/router.js`): history-based, no router library. Ordinary `<a href>` links
  are intercepted and become in-page navigation; new-tab, download and `/api` links are left
  alone. Moving between zones does a full page load so each zone keeps its own styles.
- **API layer** (`src/api.js`): a thin `fetch` wrapper. One retry on network failure or 5xx;
  4xx (e.g. 404) is returned immediately. The server's `detail` message is surfaced to the
  user, never "HTTP 400".
- **Serving**: the backend serves the built bundle (`frontend/dist`) at `http://localhost:8741`.
  In development, Vite runs at `http://localhost:5741` and proxies `/api` to the backend
  (target configurable with `VITE_API_TARGET`).
- **Chunking**: the three zones are separate lazy chunks; `Forms` and `Track` are lazy inside
  the site, so the first paint of the home page stays small.

```mermaid
flowchart LR
    subgraph Browser
        S["Public site pages"] 
        K["Kiosk voice app"]
        C["Site chat helper"]
    end
    S --> API["/api (fetch, retry once on 5xx)"]
    K --> API
    C --> API
    API --> BE["FastAPI backend :8741"]
    BE --> LLM["LangGraph planner + agents"]
    BE --> V["Sarvam / Gemini voice"]
    BE --> DB["Neon Postgres"]
```

---

## 2. Pages and routes

| Route | Page | What the citizen does here |
|---|---|---|
| `/` | Home | Illustrated start page, services grouped by office, upcoming and past meetings, call button |
| `/guide` | Guide | Step-by-step explanation of how Cheppu works, in the chosen language |
| `/services` | Services | Every service the office handles, grouped, with offices and document checklists |
| `/services/:key` | Service detail | Eligibility questions ("can I apply?"), the office, the documents; starts the kiosk with this service preselected |
| `/forms` | Official forms | Lists every indexed official form; finds one from a spoken problem |
| `/forms/:id` | Fill a form | Each field with a label in the chosen language, fillable by voice or typing, then the filled PDF |
| `/meetings` | Meetings | Upcoming/past meetings with agendas; citizens can send a question for an upcoming meeting |
| `/notices` | Notices | Office notices and government orders |
| `/track` | Track a request | Progress by mobile number, full detail with the `CH-` reference, "is it fixed?" confirmation |
| `/contact` | Call & support | Call the office (+91 79658 63004) or request a callback (number, issue, language, consent) |
| `/kiosk` | Kiosk | The full voice conversation (section 3.1) |
| any other | 404 | — |

Every inner page carries a **"Hear this"** button that reads its title and summary aloud, and
the site chrome offers three text sizes (A−, A, A+), a high-contrast toggle and an 11-language
selector.

---

## 3. User flows

### 3.1 The kiosk voice session, end to end

```mermaid
flowchart TD
    A["Kiosk page opens"] --> B["Wipe the saved session<br/>and delete it server-side"]
    B --> C["Language selection<br/>(offered on every visit)"]
    C --> D["Create the session<br/>POST /api/session"]
    D --> E{"Gemini Live for this language?<br/>te, hi, ta, kn, ml, en"}
    E -->|yes| F["Mint Live connection<br/>POST /session/id/live"]
    F --> G["Live speaks the greeting<br/>and owns the microphone"]
    E -->|"no, or slow past 12 s"| H["HTTP voice flow"]
    F -->|"Live fails later"| H
    H --> I["Mic orb records the answer<br/>(stops after 900 ms of silence)"]
    I --> J["Upload audio<br/>POST /session/id/audio"]
    J --> K["Reply text appears at once<br/>its voice is fetched separately"]
    K --> L{"Conversation step"}
    L -->|confirm / answer| I
    L -->|"verification gate"| M["ID photo sheet<br/>(section 3.4)"]
    M --> I
    L -->|draft ready| N["Letter read back for review"]
    N --> O["DONE: download, print, share<br/>CH- reference, track link"]
    O --> I
    L -->|"+ New button / spoken commands"| P["Fresh start or<br/>delete my data"]
```

Key behaviors, all read from `src/hooks/useVoiceSession.js`:

- **Shared-device privacy**: the kiosk clears the stored session id on every page load and
  asks the backend to delete that conversation. The **+ New** button does the same immediately.
- **Live vs HTTP**: for Telugu, Hindi, Tamil, Kannada, Malayalam and English the app first
  tries Gemini Live (full-duplex). If minting the connection takes longer than **12 seconds**
  or fails, the HTTP flow takes over mid-greeting so the citizen is never left waiting silently.
- **The orb** is one button with states: idle → tap to talk; listening → tap to stop and send;
  speaking → tap to skip the voice and continue; paused (after repeated silence) → tap to resume.
- **Typed answers always work**: a typing mode pauses the mic; every question also shows
  tappable choice buttons (Yes / No / Not sure where applicable).
- While the verification sheet is open, listening is held (not torn down), so resuming after
  it closes is instant.

### 3.2 One voice turn over HTTP

```mermaid
sequenceDiagram
    actor C as Citizen
    participant R as Browser recorder
    participant S as Backend
    C->>R: speaks (tap the orb)
    R->>R: endpointing: 180 ms of speech to open, 900 ms of silence to close
    R-->>C: soft earcon: "got it" (thinking state)
    R->>S: POST /session/id/audio  (WAV, speak=later)
    S->>S: speech-to-text (Sarvam, then Gemini, then OpenAI)
    S->>S: LangGraph planner turn (classify, extract, confirm, ask, draft)
    S-->>R: JSON reply: text, step, fields, choices  (audio still pending)
    R-->>C: the reply text is on screen immediately
    R->>S: GET /session/id/speech
    S-->>R: the reply's audio
    R-->>C: the voice plays; the mic reopens afterwards
```

The `speak: "later"` contract is the site's main latency trick: the reply's **text** comes back
with the turn, and only then is its **audio** fetched — the citizen starts reading while the
voice is still being made.

### 3.3 The conversation, step by step

The backend owns the state machine (`app/graph/state.py`). The kiosk renders whatever step it
returns, grouped into four progress stages:

| Step | What happens | Progress stage |
|---|---|---|
| `GREET` | Welcome in the chosen language | 1 |
| `DESCRIBE` | The problem, spoken freely; every fact in the first sentence is captured. The text is checked for immediate danger (live wire, gas leak, fire, a wall that fell): Cheppu says to call 112 first and files the request as urgent | 1 |
| `CONFIRM_TYPE` | Cheppu reads back the understood request type; confirm or correct | 1 |
| `ELIGIBILITY` | Eligibility questions before applying; "I don't know" is a valid answer | 1 |
| `NOT_ELIGIBLE` | The reason is read out; the citizen may still apply — the office decides | 1 |
| `NOTIFY` | Cannot apply now and wants to be told when the rules change: only the mobile number and name are taken, the request is remembered, and the conversation asks what else is needed | 1 |
| `COLLECT` | One question at a time for each missing field | 2 |
| `CONFIRM_VALUE` | Names, places and the mobile number are read back before use | 2 |
| `MEMBER` | Saved household members (up to 4 per mobile) are offered, or "new person" | 2 |
| `SUMMARY` | Everything read back; a missing ID check reopens the sheet | 2 |
| `LETTER_LANG` | The letter's language is confirmed | 3 |
| `DRAFT` | The letter is written (a cue plays while it is being made) | 3 |
| `REVIEW` | The letter is read aloud; ask for a change or approve | 3 |
| `DONE` | Download, print, share, the CH- reference and the track link | 4 |

Spoken commands work during any step and are parsed server-side: **repeat** the last question,
**go back** one step, **restart**, **stop**, **print** (opens the print dialog), and
**delete my data**.

### 3.4 Identity verification gate

```mermaid
flowchart TD
    A["The name is confirmed"] --> B["The gate fires:<br/>the ID sheet opens, the mic holds"]
    B --> C{"How to verify?"}
    C -->|camera| D["Take a photo of the ID"]
    C -->|upload| E["Choose an ID photo"]
    C -->|"later"| F["Skip — always allowed"]
    D --> G["POST /session/id/verify/document"]
    E --> G
    G --> H{"AI check result"}
    H -->|done| I["Sheet closes; the pending<br/>question is asked again"]
    H -->|"not sure"| J["The chip stays on screen;<br/>retry, upload again, or later"]
    F --> I
    I --> K["At SUMMARY the sheet reopens<br/>if the check is still pending"]
```

A "later" never blocks the application; the office can verify later. The photo goes to
`POST /session/{id}/verify/document` (multipart), and `POST /session/{id}/verify/skip` records
the deferral.

### 3.5 Official forms: find and fill

```mermaid
flowchart TD
    A["/forms — every official form listed<br/>with its office and question count"] --> B{"Find by problem?"}
    B -->|yes| C["POST /forms/match<br/>{problem, lang}"]
    C --> D["The matching form opens"]
    B -->|no| E["Pick one from the list"]
    E --> D
    D --> F["POST /forms/prepare<br/>fields + labels in the site language"]
    F --> G{"Fill how?"}
    G -->|"by voice"| H["Ask-all round: each empty field is<br/>read aloud, the answer is spoken in,<br/>two tries then the next field"]
    G -->|"by typing"| I["Typed fields; the English label<br/>shows as a hint in non-English languages"]
    H --> J["Download: POST /forms/fill"]
    I --> J
    J --> K["The filled PDF downloads<br/>plus a CH- reference"]
    K --> L["Direct link to /track?ref=CH-xxxxxx"]
```

- Anything left blank stays blank in the PDF, for hand-filling at the office; the page says how
  many are blank.
- The download response carries the saved record id (`x-record-id`) and the reference
  (`x-reference`); re-downloading updates the same record.
- The page also links to the matching service page ("check if you can apply") and lists the
  documents to attach.

### 3.6 Track a request

- **Mobile number only** → dates and statuses only. Anyone can type a number, so the page never
  shows what was asked for.
- **Mobile + `CH-` reference** → the request's title, status, note and history. A spoken
  reference like "c h 1 a 2 b 3 c" is normalized to `CH-1A2B3C` on the page.
- **"Is it fixed?"** — after the office closes a case, the citizen confirms (or denies) it:
  `POST /api/track/fixed`, and the answer is spoken back.
- The result sentence is read aloud automatically, and can be replayed with the **Hear** button.

### 3.7 Choosing the language

- The public site shows a language popup on the first visit; the choice is remembered per
  browser. The header dropdown changes it any time; dismissing the popup does not save anything.
- The kiosk asks for the language on **every** visit — a shared device must not assume.
- The conversation language is chosen explicitly, never auto-switched from what is spoken; the
  letter language is confirmed at `LETTER_LANG`.
- The service pages carry their eligibility answers into the kiosk (sessionStorage
  `cheppu_from`), so the citizen does not answer them twice.

---

## 4. API endpoints the website calls

All paths are under `/api`. No sign-in is needed for anything in this section.

**Session and conversation**

| Method | Path | Purpose |
|---|---|---|
| POST | `/session` | Start a conversation `{lang, speak: "later", service?, answers?}` |
| GET | `/session/{sid}` | Resume; returns the current state (also used after the verify sheet) |
| POST | `/session/{sid}/text` | Send text, a `silence` event, or a `lang` switch |
| POST | `/session/{sid}/audio` | Send recorded audio (WAV, `speak=later`) |
| GET | `/session/{sid}/speech` | Fetch the pending reply audio |
| POST | `/session/{sid}/ask` | Ask a document/office question mid-conversation (RAG), then the pending question repeats |
| GET | `/session/{sid}/transcript` | The conversation transcript |
| GET | `/session/{sid}/submission` | This session's submissions and WhatsApp delivery state |
| DELETE | `/session/{sid}` | Delete the session, its submissions and its PDF |

**Verification**

| Method | Path | Purpose |
|---|---|---|
| GET | `/session/{sid}/verify` | Current verification state |
| POST | `/session/{sid}/verify/document` | Upload/take the ID photo |
| POST | `/session/{sid}/verify/skip` | "Later" |

**Voice connection and letter**

| Method | Path | Purpose |
|---|---|---|
| POST | `/session/{sid}/live` | Mint Gemini Live connection details for this session |
| GET | `/session/{sid}/letter.pdf` | The drafted PDF (409 until it is ready; `?download=1` to download) |

**Public content**

| Method | Path | Purpose |
|---|---|---|
| GET | `/services?lang=` | Services grouped by office, translated |
| POST | `/services/{key}/eligibility` | Check eligibility `{answers, text, lang}` |
| GET | `/meetings` | Upcoming and past meetings |
| POST | `/meetings/{mid}/questions` | Send a question for a meeting `{question, name, lang}` |
| GET | `/notices` | Notices and government orders |
| POST | `/ask` | The site chat: knowledge-base answers `{question, lang, history, conversation_id, input_mode}` |
| DELETE | `/ask/{conversation_id}` | Clear the chat |
| GET | `/contact` | Support phone and calling hours |
| POST | `/callbacks` | Request a callback `{number, issue, lang, consent}` (201) |
| GET | `/track?mobile=&ref=` | Progress by mobile; full detail with the reference |
| POST | `/track/fixed` | The citizen's "is it fixed?" answer |

**Forms**

| Method | Path | Purpose |
|---|---|---|
| GET | `/forms` | The indexed form catalog |
| POST | `/forms/match` | `{problem, lang}` → the best-matching form |
| POST | `/forms/prepare` | `{form_id, lang}` → fields + labels |
| POST | `/forms/fill` | Fill the PDF from `{record_id}` or `{form_id, values, lang}`; `?inline=1` returns the bytes |

---

## 5. Voice pipeline details

**Provider order (HTTP flow).** Speech-to-text and text-to-speech try **Sarvam → Gemini →
OpenAI**; a provider that fails hands over at once, and a slow one gets a backup started beside
it with the first good answer winning. If everything fails, the browser's own
`speechSynthesis` speaks the reply. In mock mode (no provider keys), the browser's
`SpeechRecognition` and `speechSynthesis` do the whole turn.

**Recorder** (`src/hooks/useRecorder.js`): `getUserMedia` audio is watched in a recording loop
(ScriptProcessor, 4096-frame buffers). The noise floor is learned from the first ~350 ms;
speech counts when the RMS level passes `max(0.012, 2.2 × noise floor)`, "talking" locks in
after **180 ms** of speech, and recording stops after **900 ms** of silence. A manual tap that
is shorter than 300 ms counts as silence. Output is 16 kHz mono 16-bit WAV. A soft earcon
plays the moment end-of-speech fires, before the upload starts.

**Echo guard.** If most (≥ 60%) of the words "heard" are words Cheppu itself just said — a
speaker-to-mic echo — the utterance is never sent as the citizen's answer. The same guard
ignores Gemini Live's occasional "say exactly this text" leakage.

**Gemini Live.** Two tools: `cheppu_turn` sends what is heard to the same planner the HTTP
flow uses — the backend stays the single source of truth — and `cheppu_ask` answers a
document/office question from the knowledge base, after which the pending question repeats.
While Live is connected it owns the microphone; the recorder is released. Live languages:
Telugu, Hindi, Tamil, Kannada, Malayalam, English. All other languages use the HTTP flow.

**Speech playback.** The reply's audio arrives as a data URI in the turn or is fetched from
`/session/{sid}/speech`; if the audio cannot play, `speechSynthesis` speaks the text instead. A
60-second guard ends playback if a browser never fires the end event.

---

## 6. Latency behavior

- `GET /api/warm` fires (fire-and-forget) the moment the kiosk loads, waking the server, its
  database and its AI connections before the first turn.
- `speak: "later"` (section 3.2): reply text is rendered while its audio is still being made.
- The Live connection is minted after the session exists; the greeting text is already on
  screen while it connects, and the 12-second fallback keeps the first turn near-instant when
  Live is slow.
- API calls retry once on network failure or 5xx; 4xx is immediate.
- The contact fetch aborts after 10 s; the chat request can be cancelled by the user.
- The chat sends only the last four messages as history.

---

## 7. Languages

Eleven languages, one BCP-47 code each. Default: `te-IN` (Telugu).

| Code | Language | | Code | Language |
|---|---|---|---|---|
| `te-IN` | Telugu | | `mr-IN` | Marathi |
| `hi-IN` | Hindi | | `gu-IN` | Gujarati |
| `en-IN` | English | | `bn-IN` | Bengali |
| `ta-IN` | Tamil | | `od-IN` | Odia (BCP-47 `or`) |
| `kn-IN` | Kannada | | `pa-IN` | Punjabi |
| `ml-IN` | Malayalam | | | |

- Public-page copy is bundled locally (`src/siteTranslations.json`) — displaying the site in
  any language needs no AI request. Office-published content without a translation keeps its
  original wording.
- Conversation and letter translation comes from the backend's per-language catalog
  (`backend/app/data/i18n.json` and each service's `text.json`), with English fallback.
- `document.documentElement.lang` is set to the active language on every change.

---

## 8. Browser storage

| Key | Where | Purpose |
|---|---|---|
| `site_lang` | localStorage | The site language chosen in the popup/dropdown |
| `site_size` | localStorage | Text size: `1` (A−), `2` (A), `3` (A+) |
| `site_hc` | localStorage | High-contrast mode flag |
| `cheppu_session_id` | localStorage | The kiosk session id — **cleared on every kiosk load** |
| `cheppu_from` | sessionStorage | The service and eligibility answers carried from a service page into the kiosk; used once |

---

## 9. Accessibility and the elder-friendly UI

- Three text sizes and a high-contrast mode, remembered per browser.
- A skip link ("Skip to the content") and focus management: keyboard and screen-reader users
  land on the new page's main content after navigation.
- Every page head can be read aloud; the track result and the chat answers are spoken
  automatically.
- The kiosk orb is a large single button with clear states, and the screen wake lock is
  requested while the page is visible, so a session never sleeps mid-conversation.
- Mic-permission failures surface as a plain message, never a silent failure.
- The chat helper carries a standing notice: AI assistant and generated voice; check important
  details with the office; do not share identity numbers in chat.

---

## 10. Debug flags and development

URL flags (kiosk):

- `?debug=1` — show the debug panel
- `?live=0` — disable Gemini Live, force the HTTP voice flow
- `?avatar=svg` — force the SVG avatar (the live video officer is otherwise automatic when
  configured)

Local development:

```bash
# backend
cd backend
python -m venv .venv && .venv\Scripts\Activate.ps1   # Windows
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8741

# frontend
cd frontend
npm install
npm run dev        # http://localhost:5741, proxies /api to :8741
npm run build      # the bundle the backend serves at :8741
npm test           # unsaved-navigation and bundle checks
```

---

## 11. Failure behavior

| Failure | What the citizen sees |
|---|---|
| Backend unreachable / 5xx | A retry banner on the kiosk; the last recorded answer can be re-sent |
| Session gone server-side (404) | Local state is cleared and a new session starts cleanly |
| Mic permission denied | A plain message names the problem; typing still works |
| Two silences in a row | The kiosk pauses (orb shows it); a tap resumes |
| Letter not ready yet | `letter.pdf` returns 409 until the draft is done |
| Forms or a form fails to load | A note with a Try-again button; the voice path is still offered |
| WhatsApp delivery failed | The track page shows the state; a signed 7-day link is sent instead |
