"""Build the assistant walkthrough from screenshots captured with --live, without external assets."""
from html import escape
from pathlib import Path
import base64
import subprocess

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, PageBreak
from PIL import Image as Picture

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/assistant-review"
SCENES = [
    ("01-office-assistant", "Open the office assistant", "Use Cheppu · Assistant in the staff sidebar. The chat panel offers Requests, Eligibility and documents, and Conversation quality shortcuts."),
    ("02-conversation-actions", "Continue the conversation", "Ask about income certificate eligibility, then ask which documents are needed. The second request carries the selected language, recent conversation and current page."),
    ("03-documents-highlight", "Find the exact information", "Select the Documents action. The service editor opens its Office and documents tab and focuses the highlighted section."),
    ("04-unsaved-protection", "Keep unsaved changes safe", "With an unsaved document edit, ask to show pension eligibility. The normal leave-or-cancel dialog appears. Cancel retains the draft."),
    ("05-eligibility-highlight", "Open another service directly", "After reverting the test edit, ask Show pension eligibility. The assistant opens the correct service and highlights Who can apply."),
    ("06-telugu-voice-reply", "Use Telugu replies and playback", "Choose Telugu and ask about income certificate eligibility. The local service response is in Telugu. A synthetic speech sink verifies playback receives te-IN."),
    ("07-hindi-mobile-voice", "Speak in Hindi on mobile", "Choose Hindi. Synthetic recognition fills the question draft before Send. The assistant shows the Hindi answer at a 390-pixel mobile width."),
    ("08-microphone-recovery", "Recover from microphone denial", "An injected permission denial displays a localized recovery message. The question remains editable and the user can continue by typing."),
    ("09-citizen-documents", "Navigate from the public assistant", "On the citizen portal, ask Show income certificate documents. The public action opens and highlights the documents section without staff destinations."),
    ("10-citizen-sources", "Follow up on the same page", "Ask Open its sources. The current service context resolves the destination and the sources section is highlighted."),
    ("11-income-tax-clarification", "Clarify unsupported tax requests", "Ask Show income tax eligibility. The assistant explains the distinction from income certificates and offers choices without automatic navigation or tax advice."),
]

revision = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
intro = f"Captured 13 December 2026 on the multilingual-assistant-navigation branch, based on main 473151b. Guide built from revision {revision}. Disposable local API and synthetic office data; staff sign-in and speech are simulated. No production records or provider calls. This guide supplements the earlier complete portal walkthrough."
limits = "Verified by automated assertions: navigation and focus, conversation context, role boundaries, language selection, voice wiring, mobile fit, unsaved edits, errors and cancellation. Real microphone recognition, provider audio quality, production latency and conversational accuracy remain live evaluation tasks. The entire admin application is not translated by this change."
styles = getSampleStyleSheet()
styles["Title"].textColor = colors.HexColor("#145848")
styles["Heading1"].textColor = colors.HexColor("#145848")
styles["BodyText"].leading = 15
story = [Paragraph("Cheppu assistant walkthrough", styles["Title"]), Spacer(1, 18), Paragraph(intro, styles["BodyText"]), Spacer(1, 14), Paragraph(limits, styles["BodyText"]), Spacer(1, 18), Paragraph("11 illustrated steps · staff and citizen flows", styles["Heading2"])]
sections = []
for name, title, caption in SCENES:
    path = OUT / f"{name}.jpg"
    with Picture.open(path) as picture:
        width, height = picture.size
    scale = min(760 / width, 390 / height)
    story.extend([PageBreak(), Paragraph(title, styles["Heading1"]), Paragraph(caption, styles["BodyText"]), Spacer(1, 12), Image(str(path), width=width * scale, height=height * scale)])
    data = base64.b64encode(path.read_bytes()).decode()
    sections.append(f'<section id="{name}"><h2>{escape(title)}</h2><p>{escape(caption)}</p><img src="data:image/jpeg;base64,{data}" alt="{escape(title)}"></section>')

def footer(canvas, document):
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(colors.HexColor("#52685f"))
    canvas.drawString(30, 18, "Cheppu · Local review · 13 December 2026 · Synthetic speech")
    canvas.drawRightString(810, 18, str(document.page))

SimpleDocTemplate(str(OUT / "assistant-guide.pdf"), pagesize=landscape(A4), leftMargin=35, rightMargin=35, topMargin=26, bottomMargin=32,
                  title="Cheppu multilingual assistant walkthrough", author="Cheppu").build(story, onFirstPage=footer, onLaterPages=footer)
html = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cheppu assistant walkthrough</title><style>body{font:17px/1.6 system-ui;margin:2rem auto;padding:0 1rem;max-width:1100px;color:#20372e;background:#f7faf8}h1,h2{color:#145848}section{margin:3rem 0;border-top:1px solid #cedbd3;padding-top:1rem}img{display:block;max-width:100%;max-height:920px;margin:auto;border:1px solid #cedbd3;border-radius:8px}</style><h1>Cheppu assistant walkthrough</h1><p>' + escape(intro) + '</p><p>' + escape(limits) + '</p>' + ''.join(sections) + '</html>'
(OUT / "assistant-guide.html").write_text(html, encoding="utf-8")
index = "# Assistant walkthrough\n\n" + intro + "\n\n[Open the PDF](assistant-guide.pdf) · [Open the standalone HTML](assistant-guide.html) · [Behavior and API contract](../../ASSISTANT.md)\n\n" + limits + "\n\n| Step | Screenshot | What it shows |\n|---|---|---|\n"
index += "\n".join(f"| {i} | [{title}]({name}.jpg) | {caption} |" for i, (name, title, caption) in enumerate(SCENES, 1)) + "\n\nReproduce with `python frontend/tests/assistant-browser.py http://127.0.0.1:8765 --live`, then `python scripts/flow_review/build_assistant.py`. Start the disposable server first as described in [ASSISTANT.md](../../ASSISTANT.md).\n"
(OUT / "README.md").write_text(index, encoding="utf-8")
print(f"Built {len(SCENES)} illustrated steps in {OUT}")
