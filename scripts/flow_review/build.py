"""Build the screenshot guide as a standalone HTML document and a printable PDF."""
import base64
from html import escape as h
import json
from pathlib import Path

import fitz
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/user-flows"
manifest_path = OUT / "manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
manifest = {key: row for key, row in sorted(manifest.items()) if not key.startswith(("failure-", "debug-"))}
for row in manifest.values():
    row["detail"] = row["detail"].replace("ten languages", "eleven languages").replace("ten language choices", "eleven language choices")
manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

journeys = [
    ("Language and navigation", "Open Home → choose language → browse Guide and Services → change language on mobile.", "Local browser; eleven language options, persistence and blocked-storage recovery tested.", "01–09, 18–19"),
    ("Eligibility", "Services → pension → Start the check → Old age → age 30 → result → Delete saved check.", "Local API; negative result, alternatives and deletion exercised. Rules still need issuing-office review.", "12–13"),
    ("Citizen questions", "Chat or speak → ask → follow up → inspect answer → delete saved chat.", "Local fallback and fixture context checks; unsupported question, deletion and cancellation tested.", "14–16, 50–57"),
    ("Microphone and accessibility", "Speak → denied permission → type instead; use keyboard, larger text, contrast and Telugu.", "Simulated denial plus browser assertions; physical speech accuracy is unmeasured.", "84–86"),
    ("Guided application", "Kiosk → English → describe water problem → confirm → collect details → summary → draft → no changes → PDF.", "Local API through DONE and PDF download. Typed input and mock drafting; no physical microphone.", "20–25"),
    ("Optional ID verification", "Kiosk → pension problem → confirm person → ID gate → I'll do it later → continue.", "Local conversation and actual skip action. Live camera and OCR remain untested.", "89–90"),
    ("Published form", "Forms → DEMO form → enter name and request → download → reference and preview.", "Local PDF generation and download passed; synthetic template only.", "26–27"),
    ("Request tracking", "Enter mobile → limited status → wrong reference → correct reference → office response → not fixed.", "Local API; privacy boundary, error and citizen feedback exercised.", "28–29, 81–82"),
    ("Callback request", "Call & support → details → consent → submit → receipt; staff reviews and resolves.", "Local receipt; simulated outage/retry identity and staff-resolution API fixtures. No call placed.", "10–11, 87–88"),
    ("Front desk", "Add walk-in → Give token → Call next → Served.", "Real local queue lifecycle passed. Call next advances a queue, not a telephone call.", "31, 46–48"),
    ("Case handling", "Grievances → find citizen → Open → assign officer and acknowledgement → close with note → citizen checks.", "Local handling, status and history writes passed; no external notification delivered.", "32, 79–82"),
    ("Notice publishing", "Notices → enter date/title/text/source → Publish → public page → Edit → Remove confirmation.", "Local create, read, update and removal passed. Only a disposable DEMO notice was removed.", "36, 73–76"),
    ("Meetings", "Create meeting/date/time/agenda → public listing → expand agenda → inspect invitation link.", "Local publication plus invitation/empty/error fixtures. No invitation sent; vector indexing unavailable locally.", "06, 37, 70–72, 77–78"),
    ("Conversation review", "Conversations → filter → inspect evidence → correct answer/source/excerpt → Save review.", "Local review persisted. Missing data stays separate from provider failure; corrections are not auto-published.", "41, 50–52, 58"),
    ("Evaluation cases", "Verified review → expected facts → approve test case → Evaluations → select cases → run.", "Local case creation passed. Run display uses fixtures; the earlier 40-case live benchmark was not rerun here.", "53–55, 59"),
    ("WhatsApp staff support", "Connect → citizen inbox → inspect history → take over → insert template → review reply → resume assistant.", "Provider fixtures only: isolation, retries, stale history, deletion and mobile layout passed. No live message.", "39, 60–67"),
    ("Campaigns", "New campaign → name and purpose → create without recipients → inspect draft.", "Local draft saved. Start/resume, outbound calls and delivery reports require live testing.", "42, 83"),
    ("Remaining staff screens", "Overview, Citizens, Services, Forms, Knowledge base, Calls, AI models and Settings.", "Real local route smoke checks and screenshots. Credential changes, form ingestion, KB indexing and every editor branch were not exercised.", "30–44"),
]

checks = [
    ("Backend suite", "416 passed; 4 skipped", "python -m pytest -q (backend)"),
    ("Frontend unit suite", "41 passed", "npm test (frontend)"),
    ("Production frontend build", "Passed; existing bundle-size warning", "npm run build (frontend)"),
    ("Local journeys", "Passed after correcting capture-script selectors", "capture.py; actions.py; staff.py; identity.py"),
    ("Provider and recovery UI", "Passed with explicit fixtures", "fixtures.py; recovery.py"),
    ("Language browser suite", "Passed", "frontend/tests/language-browser.py"),
]

remaining = [
    "On a staging deployment, sign in with the real Neon Auth account and confirm staff access restrictions and sign-out.",
    "Test a real microphone and speaker on desktop and mobile in English, Telugu and Hindi: permission, recognition, interruption, silence, pause/resume, language changes and reconnect.",
    "Measure end-of-speech to first audible response, p50/p95, with warm and cold database runs. Separate STT, retrieval, generation and TTS. Local mock timings do not answer whether Neon or AWS is faster.",
    "Configure the intended voice provider and test LiveKit/Sarvam connections, fallback and camera/OCR with authorized test data.",
    "Verify official sources, jurisdiction and effective dates; publish reviewed KB content; run the held-out RAG set and inspect unsupported-claim/refusal failures. A 90% target is a release gate, not a claim of 100% factual correctness.",
    "With explicitly authorized test recipients, exercise WhatsApp linking, delivery/retry, telephone handoff and one campaign call. This review did not send messages or place calls.",
    "Check deployed PostgreSQL migrations, indexing, durable storage and representative concurrent traffic. Printing, native file sharing and every device/browser combination require device checks.",
]

def table(headers, rows):
    return '<table><thead><tr>' + ''.join(f'<th>{h(x)}</th>' for x in headers) + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{h(x)}</td>' for x in row) + '</tr>' for row in rows) + '</tbody></table>'

parts = [f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cheppu — user flows and screenshot review</title>
<style>
:root{{font-family:Arial,sans-serif;color:#162d32;background:#eaf0ef}}*{{box-sizing:border-box}}body{{margin:0}}a{{color:#08716d}}.page{{background:white;margin:24px auto;padding:32px;max-width:1150px;box-shadow:0 3px 20px #162d3212}}h1{{font-size:38px;line-height:1.1;margin:18px 0}}h2{{font-size:23px;margin:0 0 14px}}p,li{{font-size:15px;line-height:1.5}}.eyebrow{{font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#08716d}}.lead{{font-size:19px;max-width:900px}}.note{{background:#eff6f3;border-left:4px solid #16847b;padding:12px 18px}}.muted{{color:#50666b}}table{{width:100%;border-collapse:collapse;font-size:12px;line-height:1.4}}th,td{{padding:8px;text-align:left;vertical-align:top;border-bottom:1px solid #dce7e5}}th{{background:#eaf4f0}}.shot header{{display:flex;gap:16px;align-items:baseline;justify-content:space-between}}.shot h2{{font-size:21px}}.meta{{font-size:11px;color:#52696b;margin:4px 0 10px}}.shot img{{display:block;max-width:100%;height:70vh;margin:auto;object-fit:contain}}.caption{{font-size:13px;margin:12px 0 0}}.index{{columns:3;font-size:12px;line-height:1.8}}.index a{{display:block;break-inside:avoid}}.flow{{border:1px solid #c7dcd6;border-radius:8px;padding:16px;color:#08716d;font-weight:bold}}@media(max-width:650px){{.page{{padding:20px;margin:12px}}.index{{columns:1}}table{{font-size:10px}}.shot header{{display:block}}h1{{font-size:30px}}.shot img{{height:auto;max-height:78vh}}}}@page{{size:A4 landscape;margin:10mm}}@media print{{:root{{background:white}}.page{{width:277mm;height:190mm;margin:0;padding:0;box-shadow:none;break-after:page;overflow:hidden}}.page:last-child{{break-after:auto}}h1{{font-size:30px}}h2{{font-size:20px}}p,li{{font-size:12px;line-height:1.4}}table{{font-size:10px;line-height:1.3}}th,td{{padding:6px}}.shot header{{height:12mm}}.shot .meta{{height:8mm;margin:0;font-size:9px}}.shot img{{width:100%;height:150mm;object-fit:contain}}.shot .caption{{height:18mm;font-size:11px;margin-top:3mm}}.index{{font-size:10px;line-height:1.6}}a{{text-decoration:none}}}}
</style><body>
<section class="page"><div class="eyebrow">Cheppu / Product walkthrough / 13 December 2026</div>
<h1>User flows &amp;<br>screenshot review</h1>
<p class="lead">A reproducible local review of the citizen portal, guided application and staff workspace, with {len(manifest)} screenshots.</p>
<p class="note"><b>Ready for a team walkthrough.</b> The local paths below passed. Live voice, provider delivery, deployed database performance and official-content accuracy still need the staging checks listed in this guide.</p>
<p>Application baseline: <b>4f3ff86</b> (main, including PRs #40–#42). Captured on the <b>docs/user-flow-walkthrough</b> branch. Every name, mobile and application created for this review is synthetic. The server used a disposable SQLite database, blank provider credentials and a local-only staff identity.</p>
{table(['Check','Observed result','Reproduce'],checks)}
<p class="muted">A screenshot proves a visible state, not live delivery or factual correctness. Each screenshot states its execution mode. The simulated 1/1 evaluation display is not a measured live score. The earlier 40-case synthetic live RAG report is in CONVERSATION_QUALITY.md and was not rerun for this document.</p>
</section>''']
for start, title in [(0, "Citizen journeys"), (9, "Staff and improvement journeys")]:
    parts.append('<section class="page"><div class="eyebrow">Coverage and steps</div><h2>' + title + '</h2>' + table(["Journey", "Steps", "Evidence and boundary", "Screens"], journeys[start:start+9]) + '</section>')
parts.append('<section class="page"><div class="eyebrow">Using the guide</div><h2>Run the review with the team</h2><p class="flow">Citizen question → captured turn → staff evidence review → approved knowledge → regression case → held-out evaluation</p><p>Start with the citizen journeys, then follow the same request in Front desk, Grievances and Conversation quality. Use the missing-information list to prioritize research. Confirm the responsible office, source document, effective date and jurisdiction before publishing a correction. Keep evaluation questions separate from the material used to tune retrieval.</p><h2>Checks needed before a live pilot</h2><ol>' + ''.join('<li>'+h(x)+'</li>' for x in remaining) + '</ol><p class="muted">No deployment, live database migration, real account linking, external message or telephone call was performed in this review. Route coverage includes all fifteen staff destinations; it does not mean every editor option and production integration has been exercised.</p></section>')
items = list(manifest.values())
for start in range(0, len(items), 45):
    parts.append('<section class="page"><div class="eyebrow">Screenshot index</div><h2>Jump to a screen</h2><div class="index">' + ''.join(f'<a href="#{h(row["id"])}">{h(row["id"].split("-")[0])} · {h(row["title"])}</a>' for row in items[start:start+45]) + '</div></section>')
for row in items:
    image = OUT / row["image"]
    assert image.is_file(), image
    encoded = base64.b64encode(image.read_bytes()).decode("ascii")
    parts.append(f'<section class="page shot" id="{h(row["id"])}"><header><h2>{h(row["title"])}</h2><span class="eyebrow">{h(row["id"].split("-")[0])}</span></header><p class="meta">{h(row["url"])} · {row["viewport"]["width"]} × {row["viewport"]["height"]} · {h(row["mode"])}</p><img alt="{h(row["title"])}" src="data:image/jpeg;base64,{encoded}"><p class="caption">{h(row["detail"])}</p></section>')
parts.append('</body></html>')
html = OUT / "walkthrough.html"
html.write_text(''.join(parts), encoding="utf-8")
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto(html.as_uri(), wait_until="load")
    page.evaluate("document.fonts.ready")
    page.pdf(path=str(OUT / "Cheppu-user-flows.pdf"), print_background=True, prefer_css_page_size=True)
    browser.close()
pdf = fitz.open(OUT / "Cheppu-user-flows.pdf")
assert len(pdf) == len(items) + 6, (len(pdf), len(items))
assert all(page.get_text().strip() for page in pdf), "Blank page"
for index in (0, 1, 6, len(pdf)-1):
    pdf[index].get_pixmap(matrix=fitz.Matrix(1.2, 1.2)).save(OUT / f"review-page-{index+1}.png")
result = {"date": "2026-12-13", "application_commit": "4f3ff86", "screenshots": len(items), "pdf_pages": len(pdf), "checks": checks,
          "scope": "Local synthetic data and explicitly labelled provider fixtures; live integrations not verified"}
(OUT / "validation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
print(json.dumps(result, indent=2))
