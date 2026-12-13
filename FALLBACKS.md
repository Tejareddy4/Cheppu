# Citizen portal and provider fallback

The public site starts at `/`, with services, forms, tracking and `/guide`. The **Chat or speak** button is available on every public page. Chat keeps the last four question/answer pairs as context for grounded answers; it stays in memory and Clear chat removes it. Voice input appears as editable text before Send. Read replies aloud and Slower speech are optional. `/kiosk` remains the guided application flow.

## What happens when a service fails

| Capability | Provider order | When none can answer |
| --- | --- | --- |
| Classification, extraction, letters, grounded chat | Gemini → Sarvam → OpenAI → Claude | Existing rules/templates where available; otherwise an explicit unknown answer or error. Every provider response must pass the same Pydantic validation. |
| Transcription | Sarvam → Gemini → OpenAI | Kiosk uses browser recognition where supported. Portal fields offer another microphone tap to use browser recognition, or typing. Never fabricate a transcript. |
| Spoken replies | Sarvam → Gemini → OpenAI | Browser speech where available; the written reply stays visible. A playback failure also tries browser speech. |
| Gemini Live conversation | Gemini Live → existing HTTP conversation | Uses the transcription/text/speech chains above and retains the application state. |
| Knowledge search | Existing Gemini embeddings plus word search | Existing local word search. Do not substitute another embedding model into an index with incompatible vectors. |
| Photo verification / PDF layout analysis | Existing Gemini vision path | Existing unreadable/concern or analysis error; no automatic verification pass and no invented PDF layout. No new cross-provider vision adapter in this change. |
| Avatar video | Existing avatar provider | Existing illustrated avatar. Voice and text remain separate. |
| Database, submission, WhatsApp, telephony | Existing integrations | Surface the failure or existing retry state. Do not claim a submission/delivery succeeded or silently switch data stores. These are not interchangeable AI providers. |

Missing keys are skipped. Sarvam/OpenAI calls and each Gemini speech attempt use an 8-second HTTP timeout. Same-provider speech retries were removed. Transient failures cool down for 60 seconds, authentication/credit/rate errors for 5 minutes; Gemini also retains its existing model-level quota cooldown. Cooldowns are per process and capability, so a TTS failure does not disable Sarvam transcription. Saving AI settings clears cooldowns. Admin → AI models shows configured providers ready to try, not a live uptime guarantee.

Speech reuses the existing HTTP connection pool, audio cache and bounded parallel synthesis. The portal prefetches one next audio chunk during playback, splits long unpunctuated text into bounded requests, refreshes capability checks every 30 seconds and cancels pending speech when stopped. Voice requests have a 28-second browser cutoff; chat has a 35-second cutoff and retains the question for retry. HTTP timeouts are not absolute end-to-end latency guarantees, especially with long admin-configured model chains.

## Configure and troubleshoot

Set keys in `.env` or Admin → AI models. The supported settings are in `.env.example`. OpenAI is now used for text, transcription and synthesis; a saved key is required. Sarvam uses the [V2 chat API and structured output](https://docs.sarvam.ai/api/token-factory/chat-completions). OpenAI uses [speech](https://developers.openai.com/api/reference/resources/audio/subresources/speech/methods/create) and [transcription](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create) endpoints. API keys remain server-side.

If speech fails, check `/api/health` (`speech_listen`, `speech_speak`), the AI settings snapshot and provider logs. A configured key is not evidence of valid credits or access to a model. A browser microphone needs permission and HTTPS (localhost is allowed); browser recognition and available language voices vary. Typing and visible replies remain usable.

Validation on 13 December 2026 used synthetic, non-personal content. Sarvam and Gemini were configured locally; OpenAI was absent. Both configured providers synthesized and transcribed a short English sentence. One synthesis request took about 0.9 seconds on Sarvam and 2.2 seconds on Gemini; these are single observations, not benchmarks. A simulated Gemini outage successfully reached live Sarvam text with schema-based output after JSON-only output proved unreliable. OpenAI adapters were tested with mocked HTTP responses, not a live key. Physical microphone quality, all 11 spoken languages, slow networks and usability with older citizens still need hands-on testing.

## Checks

```powershell
cd frontend
npm test
npm run build
cd ../backend
python -m pytest app/tests -q
```

For browser checks, start an isolated mock backend with a temporary database and no external integration credentials, then point Vite at it. Do not run the browser script against production; it intercepts responses to exercise failures.

```powershell
# With the isolated backend on 8742:
$env:VITE_API_TARGET='http://127.0.0.1:8742'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5742
python frontend/tests/portal-browser.py http://127.0.0.1:5742
```

The browser script uses the existing Python Playwright dependency. It checks desktop/mobile navigation, chat history, cancellation, microphone denial, focus, Telugu, enlarged text, contrast, loading/empty/error/partial states and saves review screenshots under the ignored `docs/portal-review/` directory.

Microphone cancellation also covers pending permission and capability checks: a late permission grant releases its tracks without starting capture after chat closes. Regression tests preserve normal manual-stop audio and ensure an older request cannot interrupt a newer recording.

## Portal languages

The first visit offers all 11 supported languages with native and English names. The header dropdown can change the choice later. A valid saved choice wins over browser language; invalid/missing preferences use the first supported browser language, then English. Only an explicit choice is saved. Storage errors do not block selection. Escape/Close dismisses the popup without saving a choice.

The nine new portal locales contain 266 translated strings each, alongside existing English/Telugu copy. Missing translations and office-published content retain English/source text. Dates and browser speech use `or-IN` for Odia while the backend retains its `od-IN` code. Language changes stop existing speech/recording and ignore stale form/service responses. The separate shared-device kiosk still asks each visitor to choose a language.

Translations were generated from public UI copy and structurally checked, with no citizen data sent. Native-speaker review and real-device speech checks in every language remain necessary. To check onboarding, persistence, blocked storage, mobile layout and chat language payloads against the isolated preview, run `python frontend/tests/language-browser.py http://127.0.0.1:5742`.

## Phone support and callbacks

`GET /api/contact` exposes only the explicitly public support number and optional hours. It never substitutes the private transfer number or WhatsApp line. The configured default is the supplied public number `+917965863004`; `PUBLIC_SUPPORT_PHONE` and `PUBLIC_SUPPORT_HOURS` can override it. An empty/invalid public number hides the call link. Admin Settings accepts a 10-digit Indian mobile or an international number beginning with `+`.

`POST /api/callbacks` requires a valid Indian mobile, supported language, a short issue description, explicit consent and a UUID request key. Network retries reuse the key so they do not create duplicate requests. The current limit is three new requests per number per hour. The existing process-level database lock serializes the rate check; a distributed limiter would be needed for strict limits across multiple workers. A database failure never confirms receipt, and the form keeps the entered details for retry.

Requests persist in the `callbacks` table. Only authenticated admins can list them or record status/resolution notes through `/api/admin/callbacks`. Names, issues, consent and notes follow the existing `DATA_KEY` encryption setting; mobile numbers remain in a lookup column. Staff call using the telephone link, then mark the request in progress, unreachable, resolved or cancelled. When outbound calling is configured, each new request is queued at once, with no approval step: the campaign worker phones the citizen on its next pass (every 15 seconds), only inside the 9 am to 8 pm IST calling window and within the shared concurrency limit. A request stays pending for staff when calling is not set up, the person asked not to be called, or queueing fails. No callback time is promised. Calling hours are left unspecified until the office provides them.

Validation: `python -m pytest app/tests/test_callbacks.py app/tests/test_cases.py app/tests/test_campaigns.py app/tests/test_call_analytics.py -q` checks validation, privacy, encryption, retry identity, limits, settings and staff status updates. `python frontend/tests/callback-browser.py http://127.0.0.1:5743` checks the isolated public flow and mocks staff authentication/API responses for UI review. No telephone links are opened and no real call is placed.
