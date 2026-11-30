# Cheppu UI redesign — for non-technical, low-literacy users

Goal: open → (pick language, first time only) → speak → say/tap ✓ → Download. About 3 taps best case.
Evidence: MSR India text-free UI studies (Medhi et al.), Google Next Billion Users voice playbook, Indian ATM pilot (loop voice prompts), Avaaj Otalo (keep tap choices as fallback), Tourism_bot kiosk widget, VoiceRx VoiceBar.

## Global rules
- One screen = one thing = one big target. Full viewport, no page scroll:
  `html,body{height:100%;overflow:hidden;overscroll-behavior:none;touch-action:manipulation;user-select:none}`, `.app{height:100dvh;display:flex;flex-direction:column}`.
- Background colour per state: idle calm teal, listening warm, thinking amber, speaking blue. Colour + motion show state; no status text.
- Audio is the instruction channel. Each screen's line is spoken on entry and repeated after 8 s of no input.
- Text budget: at most one short line per screen, user's language only. No "te / English" bilingual labels (keep English in aria-label).
- Remove from the default view: Debug panel (keep only behind `?debug=1`, outside the stage), Transcript details, FieldSummary list, the "You: …" line, the language `<select>`, ProgressBar, "Download conversation", long notice sentences.
- Tapping anywhere on the stage = mic action (start / stop-and-send / interrupt).

## Screen 1 — Start
- Avatar (~45vh, smiling) above one huge round mic button (≥160 px). No text except "చెప్పు".
- Language grid (2 columns, 11 native names, ≥64 px buttons) only when no language is stored; otherwise use the stored one and show a small globe icon in a corner to change it.
- First `pointerup`: `document.documentElement.requestFullscreen({navigationUI:'hide'}).catch(()=>{})`, resume AudioContext, `navigator.wakeLock.request('screen')` (re-request on `visibilitychange`), start the session.
- Resumed session: big "continue" mic circle + avatar only.

## Screen 2 — Conversation
- Top: 4 step dots 🗣 tell → ✔ check → 📄 letter → ⬇ download.
  DESCRIBE/CONFIRM_TYPE = 1, COLLECT/CONFIRM_VALUE/SUMMARY = 2, LETTER_LANG/DRAFT/REVIEW = 3, DONE = 4.
- Avatar (~40vh), one caption line with the current question only (28–32 px, max 2 lines, aria-live; truncate if > ~90 chars), mic orb (~140 px) in the bottom thumb zone.
- Orb per state (Tourism `--lvl` CSS variable, written per animation frame, fast attack / slow release):
  idle desaturated with a tap-hint ring; listening 9-bar CSS waveform (VoiceRx VoiceBar heights `[10,22,12,28,15,22,11,18,14]`) driven by mic level; thinking 3 bouncing dots + earcon + nod; speaking orb scales with output level, tap interrupts.
- Not heard: avatar shakes head once, gentle spoken retry, never blame. After 2 failures show picture choices.
- Choices from the backend: big icon cards (≥96 px, 2 columns). Yes/no = green ✓ / red ✗. Request types use pictograms.
- Mic denied: one pictogram (mic with slash) + one spoken line.

## Screen 3 — Confirm (CONFIRM_VALUE, SUMMARY)
- CONFIRM_VALUE: big field pictogram (~96 px), the value in huge type (≥36 px), two half-width buttons ✓ green / ✗ red.
- SUMMARY: grid of collected values with pictograms (no labels, ≤6 chips, no scroll) + one ✓ "make my letter" button. Tapping a chip sends `change:<field>`.
- Pictograms: applicant_name 👤, beneficiary_name 👵, village 🏘, mandal/district 📍, since_when 📅, survey_number 🔢, description 💬, location_detail 🛣; types: pension_stopped 💰, water_or_streetlight_complaint 🚰💡, land_record_correction 🌾📜.

## Screen 4 — Letter ready (DONE)
- Avatar laughs, one line "letter ready".
- First-page preview of the PDF (~30vh, tap opens full PDF).
- Three stacked full-width buttons (≥88 px, icon above one word): ⬇ Download (primary), 📤 Share (Web Share with file, WhatsApp is the real target), 🖨 Print.
- "What to take" collapsed behind a chevron (the bot already speaks it).
- 🔊 replay button, 🔄 start over in a corner, 🗑 delete-my-data icon in a corner (two-step tap), only on this screen.

## Install / full screen
- index.html: `viewport-fit=cover, user-scalable=no`, `<link rel="manifest">`, `apple-mobile-web-app-capable`, `theme-color`.
- `public/manifest.webmanifest`: `{"display":"fullscreen","display_override":["fullscreen","standalone"],"orientation":"portrait","start_url":"/"}` with 192/512 icons.
- Safe-area padding with `env(safe-area-inset-*)`. `prefers-reduced-motion`: static ring, avatar blink + lips only.
