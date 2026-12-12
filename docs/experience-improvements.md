# Citizen assistance: successful journeys and recovery

Implemented on `feature/admin-dashboard`, using `C:/teja/Lattice-systems/Tourism_bot` as a read-only reference. Three agents worked on retrieval, voice continuity and WhatsApp; the integrated public experience and meeting imagery were reviewed separately.

## Successful journey

```mermaid
flowchart TD
  A[Citizen speaks or types] --> B{Question or application?}
  B -->|Question| C[Search current published forms, notices, services and meetings]
  C --> D[Answer from supporting information]
  B -->|Application| E[Ask and confirm one field]
  E --> F[Review the completed request]
  F --> G[Confirm submission and receive the PDF]
  E -->|Citizen asks a question| C
  D -->|Active request| H[Return to the saved pending question]
  D -->|Standalone question| I[Citizen has an answer or next step]
  H --> E
```

Example: a citizen starts a pension request, asks which papers are required, hears the published checklist, then resumes the pending field without losing confirmed details. The final request is reviewed before submission.

## Recovery journey

```mermaid
flowchart TD
  A[Question or action encounters a problem] --> B{Problem}
  B -->|Missing supporting facts| C[Explain what needs office confirmation]
  B -->|Voice interrupted| D[Stop speech and discard canceled replies]
  B -->|Connection lost| E[Use the existing recorder or typed input]
  B -->|Page or provider unavailable| F[Show an explicit retry or help step]
  C --> G[Keep the saved application state]
  D --> G
  E --> G
  F --> G
  G --> H[Resume from the current pending question]
```

Every supported question should receive an answer, clarification or an honest limitation. This does not promise factual answers to questions outside the published information. Fees, deadlines, eligibility, submission outcomes and callbacks must not be invented.

## What changed

| Area | Delivered behavior |
| --- | --- |
| Retrieval | Current published forms, notices, services and meetings are available to keyword search immediately. Stale managed vectors and unpublished drafts cannot override those records. |
| Continuous voice | Gemini Live receives microphone audio during playback to detect interruptions. Verification holds still mute. Late and canceled replies are discarded; form writes are serialized. LiveKit continues carrying the avatar stream. |
| Phone | Specific questions reach retrieval instead of receiving a generic checklist. Tool failures provide an explicit response. Existing outbound scheduling, retry and opt-out paths were tested. |
| WhatsApp | Consistent headings, numbered choices, document captions and help/recovery copy; batched inbound messages are handled, attachments receive guidance, and help preserves the current step. |
| Meetings | Two generated illustrations, upcoming/past information in IST, agenda expansion, preparation guidance and a user-controlled WhatsApp invitation link. |
| Forms and notices | Loading failures have a visible retry path instead of appearing as empty content or an endless spinner. |

## Review material

- [WhatsApp template examples and channel journeys](../backend/whatsapp-templates.md)
- [Voice architecture, success/recovery cases and provider setup](../backend/phone-agent.md#continuous-kiosk-voice-and-recovery)
- [Generated image assets and exact prompts](../frontend/public/images/meetings/README.md), created with the built-in image tool; WebP assets total approximately 530 KB.
- `deploy/aws/test_portal.py`: browser checks for images, agendas, sharing, Telugu, desktop/phone layouts and recovery states; included in CI.
- Backend and frontend regression tests use synthetic records and mocked providers. No citizen messages or calls were sent during verification.

## Remaining live verification

Live Gemini semantic quality, microphone echo/latency, LiveKit avatar synchronization, deployed Sarvam inbound/outbound routing and WhatsApp delivery were not exercised. Meta template approval and human review of the additional translations remain external steps. Official SAMPLE data still needs office confirmation.

An interrupted form action may already have completed on the server; stopping speech cannot undo it. WhatsApp deduplication remains process-local, and a provider outage can prevent delivery of a recovery reply. These limits are documented in the channel runbooks.
