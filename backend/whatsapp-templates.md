# WhatsApp messages and recovery flows

Cheppu uses the same question and form engine for WhatsApp, the kiosk and the phone line. WhatsApp messages add a consistent heading, readable spacing, numbered choices and a clear next action. Runtime copy is available in all 11 supported languages through the existing i18n files.

## Messages implemented in the application

Conversation, help and recovery use `whatsapp.chat_message`; PDF captions use `whatsapp.document_caption`. Form details and case updates retain the language of the saved request. These are Evolution chat messages, not newly approved Meta templates.

**A question with choices**

```text
*Cheppu*

Your request: pension stopped. Shall I write the letter?

1. Yes
2. No

Reply with the option number or its words.
```

**PDF delivery**

```text
*Cheppu* · 📄

Pension stopped · CH-ABC123

Review this PDF and keep a copy. The office checks your documents and makes the final decision.
```

**Help without losing the current step**

```text
*Cheppu*

Send your question as text or a voice note. Reply with an option number when shown. Type *help* to see your current step, or *restart* to start a new request.

[The saved question and its choices appear here, when available.]
```

**Recovery after a processing or reply error**

```text
*Cheppu*

I could not complete that reply. Type *help* to see your current step, or try again shortly.

[The latest saved question and choices appear here, when available.]
```

An unreadable voice note receives the localized “could not hear” message plus help. Images, documents, video, location and contact attachments receive guidance to describe the question or use the kiosk to upload/verify documents. They never become form answers automatically.

## Meeting invitation and reminder copy

Meeting cards supply the user-initiated WhatsApp share flow: a *Cheppu* invitation, published date/time in IST, description, agenda and public deep link. Cheppu has no meeting venue field, so its generated share text does not invent one. The following operator-ready drafts allow a separately confirmed venue; they do not add automatic broadcasts or claim an invitation was delivered.

```text
*Cheppu · Meeting invitation*

📍 {meeting_title}
*When:* {published_date_and_time}
*Where:* {published_venue}

{published_summary}

View the agenda and meeting details:
{public_meeting_url}
```

```text
*Cheppu · Meeting reminder*

{meeting_title}
*When:* {published_date_and_time}
*Where:* {published_venue}

Please check the latest details before travelling:
{public_meeting_url}
```

Fill these only from a published meeting. Omit missing optional information; never invent times, venues, attendance, transport, documents or refreshments. A share action opens WhatsApp for the user to review and send.

## Existing Meta document template

`send_letter` keeps the configured `WHATSAPP_TEMPLATE` and `WHATSAPP_TEMPLATE_LANG`, a DOCUMENT header, and one body parameter containing the request title and reference. Changing that parameter count would break existing approved templates. A compatible proposed body is:

```text
Your Cheppu document is ready: {{1}}.

Please review the attached PDF and keep a copy. The office checks your documents and makes the final decision.
```

The operator must configure the matching template and language in the connected account. No template was submitted for approval or sent during this work. Meta documents the template header/body component structure in its [template management guide](https://whatsappbusiness.com/blog/manage-message-templates-whatsapp-business-api/).

## Successful journeys and failure recovery

| Channel | Successful journey | Failure/recovery journey |
| --- | --- | --- |
| WhatsApp text | Ask → receive answer or choices → confirm details → review PDF | `help` repeats the saved step without advancing it; `restart` explicitly starts over |
| WhatsApp voice note | Download → transcribe → same conversation engine → formatted reply | Download/transcription failure asks the citizen to repeat or type; the form stays at its current step |
| WhatsApp webhook | Every message in a batch is handled; duplicate IDs are scoped to the sender | Malformed/own/group events are ignored; an unsupported citizen attachment gets guidance |
| Reply delivery | Provider accepts the reply/document; submission delivery status is recorded | A processing/send error gets one best-effort recovery reply; if the provider is unavailable, it is logged without message text or phone number |
| Inbound phone | Agent routes the question to the shared grounded answer or form tool | Missing information needs clarification or office confirmation; never invent an official answer |
| Outbound phone | Admin starts campaign → calling window/concurrency checks → call result recorded | Busy/no answer retries once after two hours; opt-out prevents future calls; stale calls fail after 15 minutes |
| Outbound unanswered question | Saved under Calls → staff supplies verified answer → optional follow-up | Missing facts stay unresolved until supplied; no automatic fabricated answer or unsolicited callback |

Tests mock all delivery/voice providers. Live provider delivery, actual phone calls and template-account configuration need separate verification. Message deduplication remains in memory for the existing single-process deployment; process restarts can replay an event. Provider acceptance does not prove the recipient read a message.
