# Cheppu

Cheppu is a voice-first Telugu app that turns a spoken problem into an application letter PDF.
The user speaks, the app confirms each detail back to them, and it produces a letter they can download, print or share.

## Run with Docker (one command)

```bash
cp .env.example .env        # optional: add keys, or leave empty for mock mode
docker compose up --build
```

Open http://localhost:8000. The backend serves the built frontend, the API and the PDFs.

## Local development without Docker

Backend (from `backend/`):

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
uvicorn app.main:app --reload
```

Frontend (from `frontend/`, in a second terminal):

```bash
npm install
npm run dev
```

Open http://localhost:5173. The Vite dev server proxies `/api` to `http://localhost:8000`
(override with `VITE_API_TARGET`). Add `?debug=1` to the URL to show the debug panel.

To run the frontend with hot reload in Docker instead: `docker compose --profile dev up --build frontend-dev`
and open http://localhost:5173.

## Modes

**Mock mode** (no keys needed). Used automatically when keys are missing, or forced with `MOCK_MODE=true`.
- Understanding is rule-based (no LLM).
- Speech recognition and speech synthesis use the browser APIs (works best in Chrome).
- The letter uses a plain template.

**Real mode.** Set both keys in `.env`:
- `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` (for example `claude-sonnet-5-5`) for classification, extraction and drafting.
- `SARVAM_API_KEY` for speech-to-text (`saaras:v4`) and text-to-speech (`bulbul:v3`, `te-IN`).

## Tests

```bash
cd backend
python -m pytest -q
```

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/session` | Start a session |
| POST | `/api/session/{id}/audio` | Send a spoken turn (audio) |
| POST | `/api/session/{id}/text` | Send a turn as text: `{text, event}` |
| GET | `/api/session/{id}` | Current state and collected fields |
| GET | `/api/session/{id}/letter.pdf` | Download the letter PDF |
| DELETE | `/api/session/{id}` | Delete the session and its PDF |

## Architecture

- A LangGraph **planner** is the only coordinator. It routes each turn through five agents: classifier, extractor, question, confirmer and drafter.
- Each agent lives in its own file under `backend/app/graph/`. Agents never call each other.
- The conversation moves through these states:
  `GREET → DESCRIBE → CONFIRM_TYPE → COLLECT → CONFIRM_VALUE → SUMMARY → DRAFT → REVIEW → DONE`

## Voice commands

These work at any point in the conversation:

| Say | Meaning |
|---|---|
| మళ్ళీ చెప్పండి | repeat the last prompt |
| వెనక్కి | go back one step |
| మొదటి నుంచి | start again |
| ఆపు | stop |
| నా డేటా తొలగించు | delete my data |

## Privacy

- Aadhaar, bank account and OTP are never asked for or stored.
- Such numbers are redacted from transcripts.
- Audio is never saved.
- `DELETE /api/session/{id}` wipes the session and its PDF.

## Editing data

- `backend/app/data/request_types.json`: request types and their fields.
- `backend/app/data/villages.json`: villages with their mandal and district (used for auto-fill).

The office and document values in these files are SAMPLE data. Verify them before real use.

## Demo script

Speak these lines in order. The expected app reply follows each one.

1. Tap **Start**. App: "నమస్కారం. మీ సమస్య ఏంటో చెప్పండి."
2. Say "మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ వస్తలేదు". App confirms the type **పెన్షన్ ఆగిపోవడం**. Say "అవును".
3. Say "నా పేరు రాములు". App: "అవును". Say beneficiary "లక్ష్మమ్మ". App: "అవును".
4. Say village "రామాపురం". App asks for confirmation. Correct it by voice: "కాదు, సీతారాంపురం". App: "అవును".
   Mandal and district are filled from `villages.json`. Say "అవును" for each.
5. App reads the summary. Say "ఊరు పేరు మార్చాలి", then say the new village. Say "అవును". App reads the summary again. Say "అవును".
6. App reads the letter back and asks "ఏమైనా మార్చాలా?". Say "బాగుంది".
7. The PDF is ready. App speaks the office and documents checklist. Use the **Download**, **Print** or **Share** buttons.
