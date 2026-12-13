# Live conversation review

Captured on 13 December 2026 on `feat/multilingual-assistant-navigation`. These supplement the earlier assistant walkthrough. Public answers use the disposable local API; staff answers/sign-in and all recognition/playback are fixtures. No real audio was recorded or sent to a provider.

| View | Screenshot |
|---|---|
| Citizen speaking, with Stop and Speak now | [Desktop](citizen-speaking.jpg) |
| Citizen live controls without manual Send | [Mobile](citizen-mobile.jpg) |
| Separate staff assistant speaking | [Desktop](admin-speaking.jpg) |
| Staff live controls at 390 px width | [Mobile](admin-mobile.jpg) |

The browser test verifies two automatic turns, previous-question context, voice input metadata, no microphone capture during playback, interruption, stop during a pending answer, late-response suppression, close cleanup, microphone denial and language-change cancellation. Tests use synthetic speech; real acoustic quality remains a live check.

See [behavior and reproduction](../../LIVE_CONVERSATION.md) and the [economical container guide](../../deploy/economy/README.md).
