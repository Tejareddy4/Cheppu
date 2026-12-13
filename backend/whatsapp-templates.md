# WhatsApp messages and recovery flows

Cheppu uses the same question and form engine for WhatsApp, the kiosk and the phone line. WhatsApp messages add a bold heading, readable spacing, numbered choices and italic guidance. Runtime copy is available in all 11 supported languages through the existing i18n files.

## Messages implemented in the application

Conversation, help and recovery use `whatsapp.chat_message`; PDF captions use `whatsapp.document_caption`. Form details and case updates retain the language of the saved request. These are Evolution chat messages, not newly approved Meta templates.

**A question with choices**

```text
*Cheppu*

Your request: pension stopped. Shall I write the letter?

1. Yes
2. No

_Reply with the option number or its words._
```

**PDF delivery**

```text
*Cheppu* · 📄

*Pension stopped · CH-ABC123*

_Review this PDF and keep a copy. The office checks your documents and makes the final decision._
```

**Help without losing the current step**

```text
*Cheppu*

Type your question or send a voice note. Reply with the option number when options are shown.

*restart* - start a new request
*language* - change the language
*delete my data* - remove your details

[The saved question and its choices appear here, when available.]
```

**Recovery after a processing or reply error**

```text
*Cheppu*

I could not complete that reply. Type *help* to see your current step, or try again shortly.

[The latest saved question and choices appear here, when available.]
```

An unreadable voice note receives the localized “could not hear” message plus help. Images, documents, video, location and contact attachments receive guidance to describe the question or use the kiosk to upload/verify documents. They never become form answers automatically.

## Reusable replies in the staff inbox

`frontend/src/whatsappTemplates.js` contains four complete replies in English, Telugu and Hindi. Selecting a reply prepares editable text; staff should review it for the current conversation before sending. These replies contain no unresolved placeholders and do not promise approval, completion, a deadline or a callback.

| Reply | Purpose |
| --- | --- |
| Welcome | Ask which service the citizen needs and offer text or a voice note |
| Request details | Ask for the service, a short question and the village or area |
| Status check | Ask for the Cheppu reference without implying approval |
| Office guidance | Explain that an unanswered detail needs office confirmation |

For example, the request-details reply is:

```text
*Cheppu · Request details*

Please tell us:
- The service you need
- A short description of your question
- Your village or area

_Only share what is needed for this request. Do not send Aadhaar or bank details here._
```

The composer supports `*bold*`, `_italic_` and `- ` bullet lines. Its safe preview also renders numbered choices such as `1. Continue`, preserves line breaks, and leaves unsupported markup as literal text. It renders React text nodes rather than HTML and does not automatically turn URLs into links. Nested emphasis, code blocks and strikethrough are outside this small preview's scope. Formatting follows [WhatsApp's text-formatting syntax](https://faq.whatsapp.com/539178204879377/).

These are staff reply drafts for the existing chat channel, not approved Meta Business message templates. Telugu and Hindi copy should receive native-speaker review before a production rollout.

## Meeting invitation and reminder copy

Meeting cards supply the user-initiated WhatsApp share flow: a *Cheppu* invitation, published date/time in IST, description, agenda and public deep link. Cheppu has no meeting venue field, so its generated share text does not invent one. The following operator-ready drafts allow a separately confirmed venue; they do not add automatic broadcasts or claim an invitation was delivered. (The one message Cheppu sends to many people is "you can apply now" in an automatic campaign, after an admin starts it: `can_apply_*` in `i18n.json`.)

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

### Team inbox

In **Admin → WhatsApp**, search by citizen name or the last four phone digits, then select a conversation. Incoming messages appear on the left; assistant and team replies appear on the right, with the staff sender recorded for team replies. Older messages can be loaded without losing the draft.

Choose a quick reply and language, edit the text, and review the formatting preview before sending. **Take over** pauses automatic replies for that citizen; sending a team reply also takes over. **Resume assistant** returns to the saved assistant conversation. Incoming text and voice transcripts remain visible while the team is replying, and the citizen's data-deletion command still works.

New activity keeps the recipient number server-side for routing; the inbox only displays a masked number. History saved before routing contacts were introduced remains readable but cannot be replied to until a new message establishes the contact. Deleting the citizen's WhatsApp data removes both history and the routing contact.

If a send times out, use **Check send status** before starting another message. This check does not send anything. The server keeps the original send attempt so refreshing or repeating it cannot send twice. A provider acceptance is not a delivery or read receipt.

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
