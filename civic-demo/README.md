# Cheppu civic services demo

A clickable mock of the civic services plan: one conversation engine, one citizen record, four ways in. It runs entirely in the browser with sample data. No real calls, WhatsApp messages, bookings or portal uploads happen, and there are no API keys.

## Open it

Open `index.html` in a browser, or serve the folder:

```bash
cd civic-demo
python -m http.server 5800
# then open http://localhost:5800
```

## What to try

1. **Grievance by voice:** tap the suggested replies. The officer classifies the problem, asks name, mobile and village, asks for consent, reads everything back, and saves on "yes" with a reference number. Then try the three outputs: PDF, WhatsApp share, portal queue.
2. **Hospital booking:** pick a day and a free slot. Busy slots are blocked, as a calendar free-time check would.
3. **Phone helpline:** ask "పెన్షన్ కోసం ఏ పత్రాలు తీసుకురావాలి?" or "What happened to my complaint?" with a reference or mobile number. The trace shows the Sarvam pipeline (saaras:v4 → planner → RAG or case lookup → sarvam-105b → bulbul:v4-flash) and a running cost estimate.
4. **Village calls:** pick a village and a message, run a simulated campaign to consented numbers only. Anyone who says "stop" is removed.
5. **Office dashboard:** change a case's status, then ask the helpline about it and hear the new status.

Tick **Speak replies** to hear the officer through the browser's own voice (Telugu needs a Telugu voice installed). **Reset demo data** restores the sample cases.

## Notes

- Data lives in `localStorage` under `cheppu-civic-demo-v1`, standing in for the backend (Citizen, Case, Appointment, Call log).
- `data.js` holds the request types, the sample knowledge base, villages, facilities and seed cases. The Telugu lines and document lists are samples to check against official department pages before any real use.
- Sarvam prices shown are from Sarvam's pricing page as read on 11 Dec 2026.
