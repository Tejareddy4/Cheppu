# Assistant walkthrough

Captured 13 December 2026 on the multilingual-assistant-navigation branch, based on main 473151b. Guide built from revision 94964a2. Disposable local API and synthetic office data; staff sign-in and speech are simulated. No production records or provider calls. This guide supplements the earlier complete portal walkthrough.

[Open the PDF](assistant-guide.pdf) · [Open the standalone HTML](assistant-guide.html) · [Behavior and API contract](../../ASSISTANT.md)

Verified by automated assertions: navigation and focus, conversation context, role boundaries, language selection, voice wiring, mobile fit, unsaved edits, errors and cancellation. Real microphone recognition, provider audio quality, production latency and conversational accuracy remain live evaluation tasks. The entire admin application is not translated by this change.

| Step | Screenshot | What it shows |
|---|---|---|
| 1 | [Open the office assistant](01-office-assistant.jpg) | Use Cheppu · Assistant in the staff sidebar. The chat panel offers Requests, Eligibility and documents, and Conversation quality shortcuts. |
| 2 | [Continue the conversation](02-conversation-actions.jpg) | Ask about income certificate eligibility, then ask which documents are needed. The second request carries the selected language, recent conversation and current page. |
| 3 | [Find the exact information](03-documents-highlight.jpg) | Select the Documents action. The service editor opens its Office and documents tab and focuses the highlighted section. |
| 4 | [Keep unsaved changes safe](04-unsaved-protection.jpg) | With an unsaved document edit, ask to show pension eligibility. The normal leave-or-cancel dialog appears. Cancel retains the draft. |
| 5 | [Open another service directly](05-eligibility-highlight.jpg) | After reverting the test edit, ask Show pension eligibility. The assistant opens the correct service and highlights Who can apply. |
| 6 | [Use Telugu replies and playback](06-telugu-voice-reply.jpg) | Choose Telugu and ask about income certificate eligibility. The local service response is in Telugu. A synthetic speech sink verifies playback receives te-IN. |
| 7 | [Speak in Hindi on mobile](07-hindi-mobile-voice.jpg) | Choose Hindi. Synthetic recognition fills the question draft before Send. The assistant shows the Hindi answer at a 390-pixel mobile width. |
| 8 | [Recover from microphone denial](08-microphone-recovery.jpg) | An injected permission denial displays a localized recovery message. The question remains editable and the user can continue by typing. |
| 9 | [Navigate from the public assistant](09-citizen-documents.jpg) | On the citizen portal, ask Show income certificate documents. The public action opens and highlights the documents section without staff destinations. |
| 10 | [Follow up on the same page](10-citizen-sources.jpg) | Ask Open its sources. The current service context resolves the destination and the sources section is highlighted. |
| 11 | [Clarify unsupported tax requests](11-income-tax-clarification.jpg) | Ask Show income tax eligibility. The assistant explains the distinction from income certificates and offers choices without automatic navigation or tax advice. |

Reproduce with `python frontend/tests/assistant-browser.py http://127.0.0.1:8765 --live`, then `python scripts/flow_review/build_assistant.py`. Start the disposable server first as described in [ASSISTANT.md](../../ASSISTANT.md).
