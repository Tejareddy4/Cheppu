# Gemini Live for Cheppu — plan

Live is only the ear and the mouth. The backend state machine (`run_turn`) stays the single source of truth, so there is no re-asking and no prompt drift.

## Model and connection (docs: aistudio.google.com/docs/live-api/*)
- Model `gemini-3.8-live` (stable, native audio). Do not set `thinkingLevel` (1007) or `speechConfig.languageCode` (not supported on native audio; set language by prompt).
- Browser connects directly with an ephemeral token:
  - Backend `POST https://generativelanguage.googleapis.com/v1beta/auth_tokens` (header `x-goog-api-key`), body `{"uses": 5, "expireTime": now+30m, "newSessionExpireTime": now+30m}` (VoiceRx `voicerx-apis/registration_voice.py:106-150`, but use v1beta).
  - Browser `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained?access_token=TOKEN`.
- Setup: `responseModalities:["AUDIO"]`, voice `Kore`, `systemInstruction`, `tools`, `realtimeInputConfig.automaticActivityDetection {silenceDurationMs: 900, endOfSpeechSensitivity: "END_SENSITIVITY_LOW"}`, `inputAudioTranscription:{}`, `outputAudioTranscription:{}`, `contextWindowCompression:{slidingWindow:{}}`, `sessionResumption:{}`.
- Audio: mic 16 kHz PCM16 mono as `realtimeInput.audio` base64; playback 24 kHz PCM16. Half-duplex: mute mic while the model speaks; on `serverContent.interrupted` flush playback (VoiceRx `voicerx-web/src/hooks/useVoiceRegistration.js` L52-82, L246-322, L495-585, L615-790; worklet `voicerx-web/public/audio-processor.worklet.js`).
- Greeting: the Constrained endpoint rejects empty clientContent (1007); send a scene-setting user turn instead (VoiceRx L504-519).

## One tool
`cheppu_turn(utterance: string)` — declared with `behavior: "BLOCKING"` (3.8 defaults to async).
Browser handles it: `POST /api/session/{sid}/text {text: utterance}` → TurnResponse. Tool response to the model: `{say: reply, step, choices: [labels]}`; the UI updates from the same TurnResponse (fields, choices, letter_url). Errors return `{status:"error", error}` so the model retries.

## System prompt (short)
1. You are the voice of Cheppu, helping a rural citizen write an application letter.
2. For every user utterance call `cheppu_turn` once with exactly what they said, in their language. Never answer on your own.
3. Speak only the returned `say` text, word for word. Do not add questions, advice or small talk.
4. RESPOND IN {LANGUAGE}. YOU MUST RESPOND UNMISTAKABLY IN {LANGUAGE}.
5. Keep silent until the user speaks after you finish.

## Fallback
Keep the same session id. If the token request fails, the socket closes with an error more than twice, `setupComplete` does not arrive within 12 s, or 5 s pass after the user stops with no tool call, switch to the existing HTTP flow (recorder + `/audio`).
Enable Live for te, hi, ta, kn, ml, en first (verified in Tourism_bot); keep mr, bn, gu, od, pa on HTTP until tested.

## Risks
Telugu quality unproven on 3.8-live (probe with real speech); free-tier Live quota unknown and free-tier data is used for training (use a paid key for real users); 1008/1011 reconnect loops (drop the resume handle after an error).
