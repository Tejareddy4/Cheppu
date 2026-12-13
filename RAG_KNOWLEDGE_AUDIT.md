# RAG knowledge and language audit

Reviewed 13 December 2026. The knowledge base has both missing content and language-dependent answer failures. Adding translations alone will not make every question answerable.

This PR contains an audit, read-only diagnostic scripts, and [researched additions](knowledge/research/2026-12-13.md). It does not modify application behavior, ingest documents, update a database, or publish an agent version. The full public-source export and recorded questions remain local in the ignored `docs/rag-audit-2026-12-13/` folder. Raw call transcripts, caller identities, private admin documents, and credential material are not included in this PR.

## Scope and evidence

- Inspected the configured database with PostgreSQL `default_transaction_read_only=on`, bypassing application schema initialization.
- Inventoried every active form and current public source; read all 65 stored question-log rows available at the snapshot.
- Sarvam's inbound analytics returned 21 interactions for 6–13 December, with no further page: 8 non-debug interactions and 13 debug interactions. Reviewed the 8 non-debug transcripts, including one greeting-only call. Separately reviewed the saved outbound transcript and application-side phone conversations. These populations overlap and must not be added together.
- Read a successful `application_status` trace for the latest non-debug inbound call. The tool returned no matching request and asked for a CH reference; that call is not evidence of a tool outage.
- Checked the repository phone prompt, backend answer prompt, deterministic routing, timeouts, logging, and deployment metadata. The inbound deployment reports version 8. A version 9 debug interaction is not proof that version 9 is deployed. The repository prompt describes version 4, so it is not an authoritative export of the current hosted prompt.
- The connected tools did not expose Sarvam authoring. Exact current inbound/outbound prompts, tool parameter bindings, and any separate hosted knowledge bases remain unverified. REST authoring probes returned 404; the browser inventory timed out. This audit does not certify every agent in the workspace.
- Ran 440 keyword title probes and 16 live-provider retrieval/answer probes. These are diagnostics, not an automated correctness score or an end-to-end audio test.

The [synthetic live results](knowledge/research/language-probe-results.json) preserve the returned answers and retrieval scores with source identifiers removed. They contain no citizen-call transcript.

The database inventory was captured at approximately 12:32 IST. The audit checkout was `feat/multilingual-assistant-navigation`; concurrent changes appeared later. The RAG implementation used by these scripts has no diff against the PR's `origin/main` base. Other production deployment code was not independently hashed.

## What knowledge exists

| Item | Count | Meaning |
| --- | ---: | --- |
| Stored documents / chunks | 141 / 175 | Includes private admin records |
| Private admin documents | 93 | Excluded from citizen retrieval and export |
| Stored public documents | 48 | Includes two obsolete checklist sources |
| Current public sources | 46 | 33 forms, 7 service checklists, 4 notices, 2 meetings |
| Active / inactive forms | 33 / 3 | Inactive forms excluded from current public sources |
| Added policy files | 0 | Policy folder contains only its README |
| Service checklists containing SAMPLE warnings | 6 of 7 | Not verified production checklists |
| Forms without descriptions | 23 of 33 | A title and fields do not explain a procedure |
| Forms with empty document lists | 4 of 33 | Birth certificate, death certificate, employment registration, employment modification |

At this snapshot, all current public document texts match their stored full-text versions. Two obsolete template checklists remain indexed, but the public-record filter excludes them. This check does not validate vector quality or establish that every stored fact is current.

Form source metadata includes PDF filenames. A filename alone does not establish an issuing authority, jurisdiction, current effective date, or verified checklist. The public RAG form document currently omits this provenance.

## Questions and observed gaps

| Question or intent | Evidence | Required behavior / missing information |
| --- | --- | --- |
| Change the mobile number associated with an income certificate | Recent outbound question and backend evidence retrieved the correct forms but had no procedure | Clarify account number versus application detail, state, and submission stage. Use the scoped official FAQ in the research pack. |
| Employment registration documents | Published form has an empty document list; live answer was unknown | Add an authoritative checklist with jurisdiction and review date; Suryapet's published guidance is a research source, not a statewide guarantee. |
| Income-certificate fees | Live answer was unknown | Obtain a current fee schedule for the actual state/channel; do not copy a historic AP kiosk charge into Telangana answers. |
| Meeting attendees / officials | Earlier call repeated the topic; live probe turned an attendance invitation into an answer | Distinguish invited attendees from confirmed participants. Ask which meeting; obtain organiser/attendee information. |
| Meeting venue, food, contact, cancellation | Existing records do not supply a complete event FAQ | Obtain these from the meeting organiser; general web research cannot verify a particular village event. |
| Is anyone in the panchayat office now? | Caller received an honest unknown | Requires current office availability and a verified contact; a static KB cannot guarantee presence. |
| Application status | Older calls failed; latest inbound tool ran successfully but found no request; outbound transcript returned a status | Keep personal status in authenticated tools. Verify caller binding, reference handling, and the distinction between Cheppu receipt and government approval. |
| New pension versus stopped pension | An older version answered a new application with stopped-pension documents | Preserve intent, scheme, and jurisdiction before selecting a checklist; retest current hosted versions. |
| Water/streetlight complaint | Route exists but checklist contains SAMPLE requirements | Verify the local office and actual required attachments. Do not make a photo or address proof mandatory from sample data. |
| File a complaint / transfer to a person | Older call could answer documents but failed to start filing or transfer | A workflow/tool issue; adding policy paragraphs will not repair it. |
| Follow-up promise | Outbound response said the office would get back to the caller | Logging an unanswered question is not proof of an assigned callback. Confirm a booked action before promising one. |
| Garbled or unrelated speech | Question logs include question-mark-only strings and unrelated questions marked answered | Ask to repeat or handle as out of scope. Do not treat `answered=1` as correctness. |

## Language findings

The 33 active forms include translated title aliases. Built-in checklists are constructed in English, while meeting text retains the language entered by staff. Most deterministic phone detail routing is explicitly English/Telugu/Hindi. Other languages depend more heavily on semantic retrieval and generated translation.

The exact-title probe checks whether the **expected source**, not any related source, appears in the accepted top four word matches:

| Language | Expected source found / 40 |
| --- | ---: |
| English | 39 |
| Telugu | 33 |
| Hindi | 33 |
| Tamil, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia, Punjabi | 36 each |

Total: 393/440. Some misses retrieve a related form containing the answer, so 47 misses do not mean 47 unanswerable questions. However, the Telugu water/streetlight checklist title produced no word hit, demonstrating an outage-fallback gap. Several other-language service titles themselves fall back to English, which makes their apparent score optimistic.

Live probes used the same income-document question in all 11 languages:

- The income form was retrieved in every language. Marathi nevertheless returned the standard unknown response.
- Tamil, Kannada and Odia responses omitted income proof and the photograph, although those requirements were in the retrieved text.
- Hindi and Punjabi responses contained malformed words and need native-speaker review.
- English, Telugu and Gujarati responses mixed the SAMPLE checklist with published form evidence. The sample requires Aadhaar while the form offers alternative identity/address documents. Source precedence needs to be explicit.
- The meeting response inherited a SAMPLE warning from an unrelated retrieved checklist. Warnings should follow the facts actually used.
- The first three diagnostic calls took roughly 77–79 seconds; later calls took roughly 3–9 seconds. These measurements include the diagnostic process, retrieval and generation, and do not measure production phone latency. The phone path has a shorter timeout and can take a different fallback.

The phone fallback extracts the beginning of a matched document, rather than proving the requested detail appears there. The answer prompt allows three short sentences, while the repository phone prompt requests fewer than 20 words per turn. Complete document lists need staged delivery and a way to continue, rather than silent omission.

## RAG surfaces checked in code

| Surface | Knowledge path | Remaining verification |
| --- | --- | --- |
| Public typed / voice-transcribed chat | Public routing, then `phone_lookup.answer`, hybrid retrieval and generated answer | Browser speech recognition and actual voice quality |
| Kiosk / session knowledge questions | Session language and `phone_lookup.answer` | Follow-up context and full audio loop |
| Phone direct ask | `rag.answer` | Hosted tool binding and current prompt |
| Inbound phone lookup | Deterministic records then time-bounded RAG | Current-version bilingual calls and timeout behavior |
| Outbound calls | Campaign details/FAQ, backend lookups and open-question logging | Exact hosted prompt and all recent outbound platform interactions |
| Admin assistant | Private admin records plus aggregates | Separate staff-answer evaluation; private records are not citizen knowledge |
| Quality replay | Website knowledge-answer path | Does not exercise all deterministic phone/workflow tools |

## Proposed acceptance gate

Define an answerable set per supported service: purpose, jurisdiction, eligibility, documents and alternatives, office, application steps, fees, timelines, corrections, tracking, rejection/appeal, and contact. Record explicit unknowns where the authority has not supplied a fact.

Each answer needs a source URL or authoritative uploaded document, issuing office, applicable state/district, verification date, and evidence for the exact claim. Translated questions and answers should retain those same facts. Preserve Tamil/Kannada/Odia checklist completeness and Marathi answerability as regression cases. Include Telugu spoken synonyms, romanized Telugu, mixed-language questions, topic changes, and ambiguous requests.

Evaluate retrieval, factual completeness, language clarity, successful tool execution, and latency separately. A target of every supported question receiving a grounded answer or a useful clarification is measurable; a promise to know every possible question is not.

## Reproduce

From a configured checkout:

```powershell
python backend/scripts/audit_rag_knowledge.py
python backend/scripts/probe_rag_languages.py
```

The first command performs read-only database queries and keyword diagnostics. The second also calls configured AI providers and incurs API usage. Both write local artifacts under ignored `docs/`; neither writes to the database. Do not commit generated exports or call records without reviewing their contents.

The live diagnostic deliberately skips the phone timeout wrapper, provider telemetry persistence and conversation recording. Its result is not a phone-call pass/fail result. Re-running may produce different answers.
