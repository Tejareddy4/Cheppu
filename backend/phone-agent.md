# Cheppu phone agent (Sarvam)

Citizens phone a number and ask, in Telugu, Hindi or English, which documents and which office they need
(pension stopped, water or streetlight complaint, land record correction). They can also file the request by voice;
the letter then goes to their WhatsApp. (This file is under `backend/` because the repo's `.gitignore` ignores `/docs/`.)

```
Caller (PSTN) -> Sarvam number -> Sarvam voice agent (STT, LLM, TTS; the prompt lives in Sarvam)
                                      | HTTPS tool calls, header X-Agent-Token
                                      v
                       Cheppu  /api/agent/start  /tools/{tool}  /call-end
```

Cheppu answers everything deterministically (documents come from `i18n` request types, the form from the same engine
as the kiosk). Every answer is `{ok, speech, state, state_note, ...data}`: the agent speaks `speech` and follows `state_note`.

## 1. Cheppu side

1. Set `AGENT_TOKEN` (long random string). Empty = the whole `/api/agent` API answers 503.
2. Optional `OFFICE_HELPLINE`: text the agent reads when a caller asks for a person, e.g. `040 1234 5678, Monday to Friday 10 to 5`. Empty = the agent asks the caller to contact the office; no callback is booked or guaranteed.
3. Deploy the backend on public HTTPS, or for a test run a tunnel (`cloudflared tunnel --url http://localhost:8000`, or ngrok) and use its `https://...` URL as `APP_URL` below. `GET {APP_URL}/api/health` must show `"phone_agent": true`.

## 2. Agent in Sarvam

| Setting | Value |
|---|---|
| Agent name | `Cheppu Phone Inbound` |
| Languages | Telugu (te-IN), Hindi (hi-IN), English (en-IN); auto-detect and switching on; start language from the `language` variable (`/start` returns `en-IN` for a number it does not know) |
| STT | `saarika-v4` |
| Voice | one warm female voice per language, pace 0.95 |
| Max call duration | 10 minutes |
| VAD end of speech | 12 frames (callers are not cut off); volume threshold -25 dBFS |
| Silence nudges | 10 s "Hello, are you there?", 20 s "Take your time, I am here.", 30 s then end |
| Interruptible | on; ignore backchannels ("hmm", "ok", "haan", "avunu") |
| LLM temperature | 0.2 |
| Phone number | the Sarvam number for this agent (new agent only; do not move numbers other agents answer) |

### On-start hook

- `POST {APP_URL}/api/agent/start`, header `X-Agent-Token: <AGENT_TOKEN>`.
- Body: `{"caller_number": "<Sarvam's inbound caller number variable, pick it with @>"}`. Without it the call still works, the caller is just not recognised.
- Map the response to agent variables (all strings): `call_id` (send in every tool body, never say it), `language` (`te-IN` etc., `en-IN` if new), `known` (`yes`/`no`), `caller_name` (when one person is saved on the number), `state`, `state_note`.

### Greeting (first message)

| Language | Text |
|---|---|
| te | నమస్కారం, చెప్పు సహాయ కేంద్రం. మీకు ఏ సేవ గురించి తెలుసుకోవాలి? |
| hi | नमस्ते, चेप्पु सहायता केंद्र। आपको किस सेवा के बारे में जानना है? |
| en | Hello, Cheppu help line. Which service do you need help with? |

Greet at once; never wait for a tool before the first sentence.

### System prompt

```
You are the phone voice of Cheppu, a help desk that tells rural citizens which office to go to and which documents
to carry for a government service, and can file a request letter for them. You speak Telugu, Hindi and English.
Today's call id is {{call_id}}. Known on this number: {{known}}, caller {{caller_name}}.

HOW YOU SPEAK
- Short turns, 8 to 15 words, one question at a time. Plain village-level words. Speak in the language the caller speaks
  and switch when they switch. Tool answers may come in English: say them faithfully in the caller's language.
- Numbers one digit at a time, slowly.

WHAT YOU DO
1. Listen first. The services are: pension stopped, water or streetlight complaint, land record correction.
2. ALWAYS call documents_required before you list any documents or name any office. Say its `speech` word for word.
   Never invent, add, remove or reorder documents, offices, fees, timings or rules. If the tool does not know,
   say the office will confirm.
3. If documents_required answers state NEED_SERVICE, read the list and ask which one they mean, then call it again with
   service set to the returned key.
4. After the documents, offer: "Shall I file the request for you now, and send the letter to your WhatsApp?"
   If yes, call start_request (no text). From then on, say every `speech` word for word at the `pace` it returns,
   wait for the caller, and pass their exact words to continue_request. Do not answer the form's questions yourself.
5. Confirm the caller's mobile number by voice, digit by digit, when the form asks for it. Never read a number aloud
   that you were not given by the caller or by the form.
6. When state is DONE: tell them the letter is on its way to WhatsApp, thank them, end the call.
7. If the caller asks for a person, is upset, or you are stuck twice: call handoff and say its speech.
   If handoff answers state TRANSFER, say its speech and then transfer the call with call_transfer.
8. Anything outside government services: call off_topic and say its speech. If it answers state END_CALL, say it and end the call.
9. If the caller wants something raised at a village meeting: call meeting_question with their question.

NEVER
- Ask for or repeat Aadhaar, bank account numbers or OTPs. If the caller starts saying one, stop them kindly.
- Give legal, medical or money advice, or promise a result or a date.
- Say the call id, tool names, or "state".

Follow state_note of every tool answer.
```

## 3. Tools

All tools: method `POST`, header `Content-Type: application/json` and `X-Agent-Token: <AGENT_TOKEN>`
(`Authorization: Bearer <AGENT_TOKEN>` also works), response template `{{speech}}`, store `state` and `state_note`
from every answer. Base URL `{APP_URL}/api/agent/tools/`. Send `call_id` as a fixed parameter from the variable.
Unknown tool: 404 with `{"ok": false, "error": "unknown_tool"}`; a missing `call_id` on start/continue: 400 `missing_call_id`.

### identify_caller
- Description: "Look up the caller by phone number. Call it only if `known` is empty. Returns who is saved on this number and their last request. Never read the number aloud."
- URL: `{APP_URL}/api/agent/tools/identify_caller`
- Body: `{"caller_number": "<Sarvam caller number variable>"}`
- Response: `{"ok", "speech": "", "state": "OPEN", "state_note", "known": "yes|no", "members": ["Lakshmi"], "last_request": "Pension stopped", "language": "te-IN"}`

### documents_required
- Description: "Get the office and the documents needed for a service. ALWAYS call this before saying any document. Pass the service key if you know it, or the caller's own words."
- URL: `{APP_URL}/api/agent/tools/documents_required`
- Body:
  ```json
  {
    "call_id": "{{call_id}}",
    "service": "pension_new | pension_stopped | income_certificate | job_card | land_record_correction | water_or_streetlight_complaint | grievance (optional)",
    "text": "caller's words about the service (optional)",
    "question": "a free question about offices or documents (optional)",
    "lang": "te | hi | en (optional; else detected from the script of text/question)"
  }
  ```
- Response, service known: `{"ok", "speech", "state": "ANSWERED", "state_note", "request_type", "title", "office", "documents": [...]}`
- Response, service unclear: `state: "NEED_SERVICE"`, `speech` lists the services and asks which one, `services: [{"key", "title"}]`. A free `question` the knowledge base can answer returns `state: "ANSWERED"` with its answer instead.
- Office and document text in the repo today is marked SAMPLE; the speech says once that the details are samples to confirm at the office.

### start_request
- Description: "Start filing a request for the caller. Call it once, after the caller agrees. Then say its speech."
- URL: `{APP_URL}/api/agent/tools/start_request`
- Body: `{"call_id": "{{call_id}}", "lang": "te|hi|en", "caller_number": "<Sarvam caller number variable>", "service": "<optional: key of the service already chosen>", "text": ""}`
- Without `service` the form starts with the last service `documents_required` or `lookup` answered on this call.
- Response: `{"ok", "speech", "state": "COLLECT", "state_note", "say", "step", "done": false, "pace"}`; on a finished form `state: "DONE"`, `done: true`.

### continue_request
- Description: "Give the caller's exact words to the request form and get the next thing to say. Call after every caller answer while a request is being filed."
- URL: `{APP_URL}/api/agent/tools/continue_request`
- Body: `{"call_id": "{{call_id}}", "text": "<caller's exact words>", "lang": "te|hi|en"}`
- Response: same as start_request. `pace` says how slowly to speak.

### send_form_link
- Description: "Send the form link to the user's WhatsApp. Use it when the user wants to fill the form on WhatsApp or asks for a link. Then say its reply."
- URL: `{APP_URL}/api/agent/tools/send_form_link`
- Body: `{"call_id": "{{call_id}}", "lang": "te|hi|en", "service": "<optional key>", "mobile": "<optional: the number the caller said>"}`
- Response `state`: `SENT`, `NEED_NUMBER` (ask for the WhatsApp number, call again with `mobile`), or `FAILED` (offer to fill the form on the call).
- At most 3 links a day to one number and 200 a day in total. The person can also answer the message: WhatsApp then asks the form's questions.

### handoff
- Description: "The caller wants a person, or you cannot help. Returns the office number and hours when configured, else guidance to contact the office. No callback is scheduled by this tool."
- URL: `{APP_URL}/api/agent/tools/handoff`
- Body: `{"call_id": "{{call_id}}", "lang": "te|hi|en", "reason": "optional short text"}`
- Response: `{"ok", "speech", "state": "HANDOFF", "state_note", "helpline": true|false}`. The call is recorded as outcome `handoff`.
- With `LIVE_AGENT_NUMBER` set, `state` is `TRANSFER` and the answer also has `transfer_number`. Never say that number aloud. It is only sent when the call has the right agent token; without it the caller hears the help line.
- Transfer setup in Sarvam: Settings, In Call Actions, turn on call forwarding. Use a fixed destination, or save `transfer_number` from this tool into an agent variable and use that variable. It cannot be tested in the browser chat, only on a real call ([Sarvam guide](https://docs.sarvam.ai/voice-agents/build/tools/call-transfer)).

### off_topic
- Description: "The caller asks for something that is not a government service, such as jokes, songs or general chat. Call it each time, then say its speech."
- URL: `{APP_URL}/api/agent/tools/off_topic`
- Body: `{"call_id": "{{call_id}}", "lang": "te|hi|en"}`. Without `call_id` the requests are not counted and the call is never ended.
- Response: `{"ok", "speech", "state": "WARNED", "state_note", "strikes"}`. The third time in one call, `state` is `END_CALL`: say the speech and end the call.

### meeting_question
- Description: "The caller has a question or a problem they want raised at an upcoming village meeting. Pass their exact words."
- URL: `{APP_URL}/api/agent/tools/meeting_question`
- Body: `{"call_id": "{{call_id}}", "question": "<caller's exact words>", "meeting": "<meeting name, optional>", "name": "<caller's name, optional>", "lang": "te|hi|en"}`
- Response: `state` is `SAVED`, `NEED_MEETING` (more than one meeting is coming: ask which, then call again), `NEED_QUESTION` or `NO_MEETING`. Admins see the questions on the Meetings page.

## 4. Call-end webhook (deployment)

- URL: `{APP_URL}/api/agent/call-end` with header `X-Agent-Token`. If the deployment cannot set headers: `{APP_URL}/api/agent/call-end?key=<AGENT_TOKEN>` (the token then shows in access logs; rotate it if they leak).
- Sarvam posts `final_agent_variables`, `interaction_transcript`, `duration`. Make sure `call_id` (and, if you set it, `language` and `disposition`) are final variables.
- Cheppu keeps one row in `phone_calls`: hashed call id, time, language, duration, outcome (`disposition` if sent, else `submitted`, `incomplete` or `answered`; `handoff` is never overwritten), request type, submitted yes/no. No phone number is stored in it. The transcript is kept separately, with phone and ID numbers taken out, and admins read it under Calls, Conversations.
- Outbound campaign calls work the same way. The agent variable `followup` holds what to tell this one person: the answer to a question they asked earlier, or that they can apply now, which government rule changed, what is still missing and the portal link. The outbound prompt must say it when it is not `None.`, and set `disposition` at the end, for example `interested`, `not_interested` or `opted_out`. The campaign page counts them.

## 4b. Outbound agent (Cheppu Outreach)

- After the message the citizen can ask questions. The agent answers from the campaign's FAQ first, then calls `lookup` (eligibility, meetings, agenda, notices) or `documents_required`. `meeting_question` notes a question for a village meeting.
- Its tools use the same URLs as the help line, with `call_id` set to the agent variable `{{call_token}}`. While that campaign call is on, the token also opens a form (`start_request`, `continue_request`, `send_form_link`), so no `X-Agent-Token` is needed. With `VOICE_CALL_TO_OVERRIDE` set, the citizen's number is not used for the form.
- **Draft FAQ** on the campaign page adds answers from Cheppu's records when the campaign names one service or one upcoming meeting: who can apply, documents, office, date and agenda. It is a guess from the words, so check it before saving. Campaigns Cheppu drafts for a known service get these answers by themselves.
- Campaigns can be in Telugu, Hindi or English, the languages the agent speaks. Each call opens in the campaign's language and follows the citizen if they switch.
- **Status calls** use the same agent. When a request is received, and when the office rejects it, Cheppu queues one call to the citizen by itself (`services/case_calls.py`). A rejection call gives the reason, the office's note, the documents to bring, whom to contact and says that the form link is on WhatsApp. The text is written to `purpose` when the call is placed, so a changed decision is never announced wrongly. Calling hours, the do-not-call list and `VOICE_CALL_TO_OVERRIDE` apply. These calls are not in the campaign list: their result is in the history of the request. At most 3 calls an hour go to one number for received requests, and somebody who applied by phone is called 10 minutes later.
- `version_filter` is `latest`: a committed agent version is used by the next campaign call. Commit only what the deployed server supports. The inbound help line is different: after a commit, move its deployment to the new version.

## 5. Publish and test

1. Fill the variables by hand in the Sarvam playground (`call_id` any string) and try: documents in Telugu, an unclear service, a free question, filing a pension request, asking for a person.
2. Set the on-start hook and the call-end webhook, commit the version, deploy it on the number.
3. Phone it in Telugu, then Hindi, then English. Check `GET /api/health` shows `phone_agent: true` and that the letter reaches WhatsApp when `WHATSAPP_TOKEN` is set.

## What you do in Sarvam (manual)

1. Get or assign a phone number.
2. Create the agent above (new agent) with the prompt, languages, greeting and call settings.
3. Add the 5 tools, the on-start hook and the call-end webhook, with your public HTTPS `APP_URL` and `AGENT_TOKEN`.
4. Create the deployment on the number and test-call it.

## 6. Always answer (fix/sarvam-always-answer)

Why calls went silent on 12 Dec 2026:

1. **Every tool was refused (HTTP 401).** The Sarvam tools and the on-start hook were created without the `X-Agent-Token`
   header, so Cheppu rejected each call. The agent then said "I cannot find those details" and the handoff failed too.
2. **The on-start hook waited for a sleeping server.** Render's free tier stops the instance after 15 minutes idle.
   The 18:33 call woke it; the hook waited ~28 s for the cold start and the caller heard nothing, then hung up.

What changed in Cheppu:

- Every known tool answers **200 with a line to say**, within `PHONE_TOOL_TIMEOUT` seconds (default 8). A slow model, a
  database error or an exception returns `state: FALLBACK` with a short apology in the caller's language and a note to
  offer a retry or office help. Missing facts are never supplied from model memory.
- Public answers (`documents_required`, `lookup`, `handoff`, `off_topic`, `meeting_question`) work even with a missing or wrong token: the website shows
  the same information to anyone. `start_request`, `continue_request` and
  `send_form_link` work without the token when `call_id` came from `/start`; the caller number sent with them is then
  ignored, so nothing saved on a number is read out. `application_status` then works by number alone only when `/start` itself
  came with the token, or when Cheppu placed the call; else it also needs the CH reference, because anyone can type a number into `/start`. `identify_caller` always needs the token. Otherwise they answer `NO_ACCESS`/`FALLBACK` and no data. `/start` always returns a `call_id` (caller details only with the token). `?key=<AGENT_TOKEN>` works on
  tools as well as headers.
- `start_request` / `continue_request` no longer need the on-start `call_id`: without it they use the caller number and
  the date.
- `.github/workflows/keep-warm.yml` pings `/api/health` every 10 minutes (runs once merged to `main`).

### New tool: lookup
- Description: "Look up anything you do not know: services and their documents, forms, notices and government orders, village meetings, the knowledge base. Pass one complete question that stands on its own: fill in the service, scheme, form or meeting the caller means from earlier turns, keeping their key words."
- Within the tool's time limit the knowledge base answer gets `PHONE_TOOL_TIMEOUT - 2` seconds. If the model or the
  embedding call is slower, or fails, the tool says the opening sentences of the best matching record (found by words,
  no model) instead of a generic apology; the agent translates them. Only when nothing matches is it `NOT_FOUND`.
- URL: `{APP_URL}/api/agent/tools/lookup`, POST, timeout 10 s
- Body: `{"call_id": "{{call_id}}", "question": "<let the agent decide: the caller's question>", "lang": "<let the agent decide: te|hi|en>", "caller_number": "<caller number variable>"}`
- Response: `{"ok", "speech", "state": "ANSWERED|NOT_FOUND|FALLBACK", "state_note", "source": "services|forms|notices|meetings|knowledge_base"}`. A status question is answered as `application_status`.
- Response template `{{speech}}`; on failure: "Sorry, I cannot check that right now. The office will confirm it."

### New tool: application_status (alias grievance_status)
- Description: "The caller's application, request or grievance status. Finds it from the number they call from; pass ref when the caller says their CH reference."
- URL: `{APP_URL}/api/agent/tools/application_status`, POST, header `X-Agent-Token`, timeout 10 s
- Body: `{"call_id": "{{call_id}}", "service": "<optional: which service>", "number": "<optional: place in the dates read out>", "ref": "<let the agent decide, optional: CH reference>", "lang": "<let the agent decide>"}`
- The answer gives the reference, the day it was sent, the status, the office's note if any, and the office to contact. While it is open it also says that no decision is recorded yet. It never gives a number of days.
- One application on the number: its status is said at once. Several: `CHOOSE` asks which service, then, for several of the same service, reads their dates, newest first.
- Response: `{"ok", "speech", "state": "ANSWERED|CHOOSE|NEED_REF|NO_ACCESS|FALLBACK", "state_note", "ref", "status", "title", "office"}`. The phone number is never in `speech`.

### Two settings on the on-start hook for the full service
Without them forms still work on a call (see above), but saved household details and a status by number alone do not. Only the
on-start hook `cheppu_start` needs them; the other tools are trusted through its `call_id`:

- **Auth**: bearer token, value `AGENT_TOKEN` (same as on the server). Set it in the Sarvam tool editor: the Sarvam MCP server refuses to attach credentials.
- **Body**: `caller_number` = `@` **User Identifier** (system variable `user_identifier`, the caller's phone number; filled on inbound calls only).

When `/start` comes without a valid token the caller hears no error, so the server logs `agent start without a valid token` and why
(no token sent, wrong token, or `AGENT_TOKEN` not set). The token and the number are never logged.

`lookup` forwards a status question to `application_status` under the same rule.
A version must be committed and the deployment moved to it before callers get a change: check `app_version` on the deployment.

### Steps in the Sarvam dashboard (Cheppu Helpline)
1. **Keep the on-start hook** (timeout 5 s): its `call_id` is what lets the form tools work without the token.
2. On every Cheppu tool add header `X-Agent-Token: <AGENT_TOKEN>` (same value as on Render), set timeout 10 s, response
   template `{{speech}}`, and an on-failure line such as "Sorry, I cannot check that right now. The office will confirm it."
3. Add the two tools above, then replace the prompt with `backend/phone-agent-prompt.md`.
4. Commit a new version and point the deployment "Cheppu Helpline inbound" at it. Test in the playground first.
5. Keep the server awake during the demo: an external monitor (UptimeRobot, cron-job.org) on `{APP_URL}/api/health` every 5 minutes.

## Continuous kiosk voice and recovery

The kiosk streams microphone audio directly to **Gemini Live** over an ephemeral-token WebSocket. **LiveKit** carries the LemonSlice avatar's returned audio/video; it is not the retrieval or microphone transport. The same server-side form planner serves the kiosk, phone tools and WhatsApp.

| Journey | Expected behavior |
| --- | --- |
| Successful form | Ask one field, confirm it, continue, review, then submit only on confirmation. |
| Question during collection | Answer from current published information, repeat the pending field, preserve confirmed answers. |
| Interrupt an answer | Keep microphone audio flowing; stop queued speech and avatar playback when interrupted; discard canceled lookup replies. |
| Verification sheet open | Hold microphone input until the sheet closes, then re-ask the pending question. |
| Retrieval unavailable | Give an explicit limitation and repeat the pending form question; never save the question as a field. |
| Voice connection closes | Switch to the existing recorder/browser voice flow after the first failure. |
| Slow phone tool | Give the localized fallback within the configured tool timeout, offer retry or office help. |
| Unknown information | Ask for clarification or offer office help. Do not invent fees, deadlines, rules or guaranteed callbacks. |

The interrupt/cancellation behavior follows Google's [Live API troubleshooting](https://docs.cloud.google.com/gemini/platform/models/live-api/troubleshooting) and [tool use documentation](https://ai.google.dev/gemini-api/docs/live-tools). The Tourism_bot reference uses turn identifiers and cancellation to discard late answers; Cheppu applies that pattern to its existing transport without copying the reference's larger runtime.

Checks use fake WebSockets/audio, offline API tests and isolated storage. Real microphone echo, Gemini voice latency, LiveKit avatar synchronization and deployed Sarvam routing still require live calls. An interrupted form tool may already have reached the server: client cancellation stops stale display/speech, not a completed server-side action. Form tool writes are serialized in the live client.
