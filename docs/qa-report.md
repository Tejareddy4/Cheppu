# Cheppu QA report (2026-11-30)

Scope: text API for all 3 request types in te-IN, en-IN and hi-IN (pension only for hi), voice commands, noise inputs, PDFs rendered with PyMuPDF and viewed, and Gemini Live runs through `live_e2e.py` (te, en, hi).
Gemini text models were flaky during the run (429/503, then "all Gemini models cooling down"), so the app was often on rule fallback. Bugs are tagged **[LLM]** or **[RULES]** by the mode they were seen in. No app code was edited.

## Ranked bugs

### HIGH
**1. [LLM] The beneficiary is silently set to the applicant even when the user says "my mother".** Seen in 4 of about 8 LLM-mode runs: te text, te two-problem text, en Live, hi Live.
- Repro (te): `మా అమ్మకు రెండు నెలల నుంచి పెన్షన్ రావడం లేదు` -> `అవును` -> `సోము` -> `అవును`.
- Expected: the app asks "పెన్షన్ ఎవరికి రావాలి?".
- Actual: the question is skipped and `beneficiary_name = సోము`. The letter says "సోము గారికి … పెన్షన్ రావడం లేదు", which is the wrong person. The next answer (the mother's name) then lands in `village`.
- Repro (en): "my mother has not got her pension for two months" gives the same result. Repro (hi): "मेरी माँ की पेंशन…" gives the same result.
- Same input gave the correct prompt in other runs, so it is nondeterministic.
- Suspect: `extractor._extract_llm` (`is_self`) -> `extras["self"]` -> `planner.advance()` (`c.fields.setdefault("beneficiary_name", applicant_name)`). A relation word (`extras["relation"]`) should veto `self`.

**2. [both] COLLECT stores anything as the field value: yes/no words, noise, echoed questions, instructions.** Then the user confirms it.
- te: at the district prompt say `అవును` -> "జిల్లా: అవును. సరేనా?" -> `అవును` -> letter "అవును జిల్లా".
- en: at the mandal prompt say `हाँ` -> `Mandal: हाँ`. At the beneficiary prompt say `sari`, `haan` or `ok` -> stored as a name.
- te: at the name prompt say `ఊఁ ఊఁ .... హ్మ్` -> name "ఊఁ ఊఁ హ్మ్".
- te: at the name prompt say `మీ పూర్తి పేరు` (echo of the question) -> name "మీ పూర్తి" -> confirmed and kept.
- te: `ఏంటి మీరు అడిగింది` -> stored as the beneficiary name.
- en: at the "since when" prompt say `change the village name` -> `since_when = "change the village name"`. This ended up in the letter as "…pension change the village name".
- te: `బ్యాంకులో డబ్బులు పడటం లేదు` (a sentence) after "change my name" -> stored as the applicant name.
- Suspect: `extractor.extract_field_rules` / `clean_value` have no validation for `kind == "name"/"place"`. `planner._after_extract` accepts any non-empty value. A yes/no-word and length/token check, plus handling of commands such as "change X" inside COLLECT, is missing.

**3. [both] English and Hindi sessions show Telugu-script place names, and the letters contain them.**
- en: `Ramapuram` -> "Village: రామాపురం. Is that right?". `Guntur` -> "District: గుంటూరు".
- en letter body and subject: "…problem in రామాపురం village", "పెద్దపల్లి mandal, గుంటూరు district" (visible in the rendered PDF).
- Suspect: `extractor._place` returns `row[kind]` (always the Telugu field). It should return the `_en` field or the transliterated one for non-Telugu sessions. The same applies to `implied` mandal/district.
- The redaction placeholder `[నంబర్ తొలగించబడింది]` (`privacy.redact`) is also Telugu in every session.

**4. [both] Fuzzy place match swaps an unlisted place for a different listed one, and the user cannot get out of it.** Threshold 0.72 in `village_match.match`.
- en: mandal prompt `Pedapalem` -> "Mandal: పెద్దపల్లి" (Peddapalli, a different place). Reply `no, Pedapalem mandal` -> the same wrong value comes back. The user can only say yes and send the wrong mandal.
- Suspect: `_place` is applied again to the corrected value in the `no, <value>` path (`planner._after_confirm`, CONFIRM_VALUE). There should be a "keep my spelling" path. The ratio is too loose for short names.

**5. [both] Command words inside normal answers trigger voice commands.** `planner.detect_command` runs on any utterance of 6 tokens or fewer, before the field answer.
- en, at the street prompt: `near the bus stop` -> "OK, I have stopped…" (pause) and the answer is lost.
- en: `ten days back` and `back side of the temple` -> "OK, let us go back" (step history popped).
- te: `వెనక్కి` inside an address has the same effect.
- Fix idea: only treat as a command when the whole utterance is the command phrase.

**6. [LLM] Free fields are auto-accepted without confirmation or a question.**
- `planner.advance` copies "free" candidates straight into `fields`. `since_when`, `location_detail` and `description` are pre-filled from the first sentence.
- te water complaint: `location_detail = "మా వీధిలో"` ("in our street") became the "street/area" fact without being asked.
- Description is never asked (the "anything more?" question is dead). It is the entire first utterance, so the letter repeats the same sentence twice ("…రెండు నెలల నుంచి పెన్షన్ రావడం లేదు. సమస్య వివరాలు: మా అమ్మకు రెండు నెలల నుంచి పెన్షన్…").
- With two problems in one sentence, the pension letter's details include the water problem text ("…నల్లా నీళ్ళు కూడా రావడం లేదు").

### MEDIUM
**7. [both] A direct correction at a confirmation (no "no") is "not heard", in a loop.** The first Telugu example below is the common voice case.
- te: `నా పేరు రాము కాదు సోము` -> "సోము. సరేనా?" -> `రాము` -> "సరిగ్గా వినపడలేదు…" (repeats).
- te: survey number confirm -> `123 బై 4` -> "not heard".
- Suspect: `confirmer.interpret` returns `unclear`; `planner._after_confirm` returns `_not_heard`. A short unclear answer at CONFIRM_VALUE should be re-extracted as the corrected value.

**8. [both] A number word or digit at SUMMARY or a confirm selects a button.** `confirmer.interpret` treats any token in the numbers map as a choice when there are choices and the utterance is 3 tokens or fewer.
- te, at SUMMARY: `రెండు నెలల నుంచి` -> "సరే, మీ పేరు మార్చుదాం" (choice 2 = change name; the confirmed name is wiped).
- Same risk at CONFIRM_VALUE ("రెండు" = 2 = No).

**9. [RULES] Number-type field stores the whole phrase.**
- te land: `సర్వే నంబర్ నూట ఇరవై మూడు బై నాలుగు` -> confirm "సర్వే నంబర్: సర్వే నంబర్ నూట ఇరవై మూడు బై నాలుగు". The letter then says "విషయం: సర్వే నంబర్ సర్వే నంబర్ నూట ఇరవై మూడు…".
- Suspect: `extract_field_rules` `number` branch falls back to `clean_value` when there are no digits. Number words are not parsed and the filler "సర్వే నంబర్" is not stripped.

**10. [RULES] The weak rule fallback is what users get whenever Gemini is cooling down.**
- te: `మండలం గంగాధర` -> mandal "మండలం గంగాధర".
- en: `our village is Chintalapadu` -> village "our village is Chintalapadu" (it is in the letter's address). `her name is Lakshmamma` -> "her Lakshmamma".
- en: "since two months" is not extracted (the `_SINCE` regex is Telugu-only).
- The LLM path handled these correctly ("Chintalapadu", "Lakshmamma", "two months").

**11. [LLM] The LLM extractor altered the user's words.** Seen once.
- Input `…రెండు నెలల నుంచి పెన్షన్ రావడం లేదు` -> `since_when = "రెండు మెలల నుంచి"` and description "పెన్శన్". These went into the summary and the letter.
- Suspect: `_extract_llm` output is not checked against the source text (a substring or similarity check would catch this).

**12. [both] Changing the village to an unlisted one keeps the old mandal and district as confirmed.**
- te water, at SUMMARY: `ఊరు పేరు మార్చాలి` -> `చింతలపాడు` -> `అవును` -> straight back to SUMMARY with mandal శంకర్‌పల్లి and district రంగారెడ్డి (the old village's), and the letter uses them.
- Changing to a listed village (నర్సాపూర్) correctly re-asks mandal and district.
- Suspect: `planner._merge(refresh_implied=True)` only refreshes when `implied` is non-empty.

**13. [both] Latency (see the timing section).**

**14. Gemini Live problems (live_e2e).**
- te: Arabic-script characters leak into the spoken output transcript ("ينట్ కావాలి?", "ينషన్ పొందే వారి పేరు", "می ఊరు పేరు"). hi: "पेंशन بند होना".
- te: `మా అమ్మ పేరు లక్ష్మమ్మ` was heard as `మా అమ్మ`, so the beneficiary became "మా అమ్మ" (the name was dropped).
- te, first run: the WebSocket dropped (BrokenPipe, no close frame) right after the 7th tool call. It did not recur on the second run, so it is intermittent.
- te, second run: the final `GET /api/session/{id}` at REVIEW timed out at 5 s. `get_session` runs TTS synchronously.
- Live correctly collapsed the self-correction `రాము కాదు సోము` into `నా పేరు సోము`, and en "Ramu, no sorry Somu" into `Somu`. No tool-call failures. Replies stayed in the session language apart from the glyph leak.

### LOW
15. The LETTER_LANG step is unreachable. `planner` goes SUMMARY "yes" -> DRAFT with `letter_lang = c.lang`, so a Telugu speaker cannot choose an English or Hindi letter.
16. At DONE any text just repeats the DONE message. "change the village name" is ignored, so the only edit path after DONE is "new letter".
17. Readback grammar in te and en: "ఈ లేఖ మండల పరిషత్ … గారు." (should be గారికి). en: "This letter is to Gram Panchayat Secretary".
18. `description` is shown in the SUMMARY with raw colloquial text.
19. The English letter subject has a doubled phrase when `since_when` is garbage (see #2).

## Timing
- Rule-mode text turns: 0.0-0.1 s.
- LLM-mode text turns: about 0.8-1.4 s.
- Slow `/text` turns (over 4 s):
  - 15.7 s: first LLM call during failover (several models tried in a row, 503/429).
  - 10.1 s: te COLLECT answer `అవును`.
  - 8.4 s: SUMMARY -> DRAFT (LLM drafter).
  - 5.9 s: te final `సరిపోతుంది` (REVIEW -> DONE, with PDF).
  - 3.6-3.7 s: first classification turn.
- With `speak:true` (the browser default) each turn also blocks on server TTS: 5.9 s, 3.0 s, 4.2 s, and 0.0 s on a cache hit.
- Live reply latency, first model audio: 0.4-0.6 s for the greeting. First user turn 5.4-12 s (te 10-12 s, hi 5.4 s, en 6.2 s). Later turns 1.4-4.2 s.

## What works
- Full flows to DONE with a downloadable PDF: te pension, te water, te land, en pension, en water, hi pension. The second-problem offer (pension then water) works and reuses name and village.
- PDFs render cleanly for te and hi (rendered and viewed, no broken glyphs). en renders, apart from the Telugu place names in #3.
- Letters hold only confirmed facts, no invented numbers or names. Digit check in `draft_llm` and the template fallback both held. Sample-note footer is present.
- Self-correction `రాము కాదు సోము` -> సోము, `my name is Ramu, no sorry Somu` -> Somu, and `no, Lakshmi` / `కాదు రామాపురం` at a confirm all work.
- Unlisted village `చింతలపాడు` is accepted and mandal/district are asked. Listed villages pre-fill mandal and district and re-confirm them. Change-field by voice (te `ఊరు పేరు మార్చాలి`, en `change the village name`) works at SUMMARY and re-confirms implied fields for listed villages.
- Commands work in te and en: repeat, back, start again (te `మొదటి నుంచి` and "start again"), stop/pause, delete my data (session returns 404 afterwards).
- Empty, whitespace, "hello", "hmm hmm", unsupported problem, and silence events are handled with an example prompt and later a pause. Replies stayed in the session language only (apart from #3 and #14). A Telugu `అవును` in an English session is accepted at the confirm steps.
- The name is never asked twice after being confirmed. Aadhaar and phone numbers are redacted in the transcript.
- LLM failover works (rule fallback keeps the flow alive).
