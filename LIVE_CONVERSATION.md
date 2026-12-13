# Continuous assistant conversation

Choose **Live conversation**, above the citizen Chat or speak button or inside the staff assistant. After one start action, Cheppu recognizes a question, sends it to the appropriate assistant, reads the answer, then automatically listens for the next question. There is no Send step between live turns. The normal microphone-and-text workflow remains available after Stop.

The three parts are coordinated by one cancellable session: **speech recognition → citizen or staff assistant/RAG → speech playback**. They share recent conversation context through the existing bounded API contract. Public transcripts retain their existing quality-review behavior and mark live questions as voice input. Private staff answers still require admin authentication. Raw audio is not added to conversation history.

The microphone is released while a reply plays to avoid capturing the assistant's own voice. **Speak now** interrupts playback or a pending answer and starts a fresh listening turn. This is automatic turn-by-turn conversation, not simultaneous full-duplex audio or automatic spoken barge-in. The existing `/kiosk` WebRTC/Gemini Live path remains available for that separate guided-application experience.

**Stop conversation**, closing the panel, changing language or hiding the browser tab cancels the current request and releases listening/playback. Late results cannot speak or restart the mic. A provider/recognition failure returns to manual input with the question retained when available. One minute of silence or a 15-minute session pauses the loop; start again to continue with the existing history. Explicit page navigation closes the panel and ends listening so the highlighted information can be reviewed.

Live controls are translated into all 11 supported languages. Each answer uses its reply locale for playback. Configured speech providers handle transcription/playback, with existing browser fallbacks; recognition and voice availability depend on the browser/provider. Live mode sends recognized text automatically, so do not dictate sensitive information you do not want submitted.

## Validation

`frontend/tests/live-conversation.test.mjs` exercises two automatic turns, no capture during playback, cancellation in every stage, late results, interruption, error stops, silence/session limits and localized controls. `frontend/tests/live-chat-browser.py` exercises both UIs, history transmission, citizen voice metadata and cancellation with synthetic recognition/playback. Staff API responses are fixtures in this browser test; the separate assistant backend tests cover its real endpoint.

```sh
# Repository root, after building the frontend; isolated review server in a separate terminal
python scripts/flow_review/serve.py
python frontend/tests/live-chat-browser.py http://127.0.0.1:8765
```

[Citizen desktop](docs/live-conversation/citizen-speaking.jpg) · [Citizen mobile](docs/live-conversation/citizen-mobile.jpg) · [Staff desktop](docs/live-conversation/admin-speaking.jpg) · [Staff mobile](docs/live-conversation/admin-mobile.jpg)

For a live container, follow the [economical Docker setup](deploy/economy/README.md). Actual acoustic quality, accents, real provider latency and concurrent-user capacity require live measurements; simulated speech tests do not establish those results.
