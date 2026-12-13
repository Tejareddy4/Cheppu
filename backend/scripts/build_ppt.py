"""Build the Cheppu product-review deck (docs/Cheppu-Product-Review.pptx).

Every number on the slides is validated against the repository:
  - 11 languages            app/data/i18n.json
  - 18 service categories   app/data/services/* (folders)
  - 7 kiosk menu services   folders with service.json
  - 81 official PDFs        count under app/data/services/**/forms
  - 79 MeeSeva PDFs         scripts/fetch_meeseva_forms.py FORMS
  - 132 API endpoints       walk of app.main (70 under /api/admin)
  - 406 tests / 41 suites   pytest -q (feat/ppt tree, main #40, Dec 2026)
  - 40/40 RAG eval, 1.6 s   docs/quality-live-results.json
  - 48 merged PRs           count of (#NN) squash commits on origin/main

Run from backend/:  .venv\\Scripts\\python.exe scripts\\build_ppt.py
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

# ---------------------------------------------------------------- design system
F = "Calibri"
FL = "Calibri Light"

INK = RGBColor(0x1E, 0x2E, 0x38)  # near-black slate
MUT = RGBColor(0x5C, 0x6B, 0x73)  # muted grey
TEAL = RGBColor(0x0D, 0x5C, 0x55)  # primary
TEAL_DK = RGBColor(0x07, 0x33, 0x2F)  # dark background
TEAL_MD = RGBColor(0x0F, 0x6E, 0x66)
ACCENT = RGBColor(0xE8, 0x87, 0x1E)  # saffron
ACCENT_DK = RGBColor(0xB5, 0x66, 0x0C)
BG = RGBColor(0xF6, 0xF8, 0xF7)
CARD = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xD9, 0xE2, 0xDD)
CHIP = RGBColor(0xEA, 0xF1, 0xEE)  # light teal tint
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FOG = RGBColor(0xB8, 0xCF, 0xC9)  # light text on dark
FOG2 = RGBColor(0x93, 0xB2, 0xAB)

SW, SH = Inches(13.333), Inches(7.5)
MX = Inches(0.6)  # side margin
CW = Inches(12.133)  # content width

prs = Presentation()
prs.slide_width, prs.slide_height = SW, SH
BLANK = prs.slide_layouts[6]


def slide():
    return prs.slides.add_slide(BLANK)


def sh(s, x, y, w, h, fill, line=None, shape=MSO_SHAPE.RECTANGLE, lw=0.75, radius=None):
    x, y, w, h = map(Inches, (x, y, w, h))
    a = s.shapes.add_shape(shape, x, y, w, h)
    a.shadow.inherit = False
    if fill is None:
        a.fill.background()
    else:
        a.fill.solid()
        a.fill.fore_color.rgb = fill
    if line is None:
        a.line.fill.background()
    else:
        a.line.color.rgb = line
        a.line.width = Pt(lw)
    if radius is not None:
        try:
            a.adjustments[0] = radius
        except Exception:
            pass
    return a


def rrect(s, x, y, w, h, fill, line=None, radius=0.055, **kw):
    return sh(s, x, y, w, h, fill, line, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=radius, **kw)


def tb(s, x, y, w, h, anchor=MSO_ANCHOR.TOP):
    t = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = t.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
    return tf


def para(tf, runs, size=11, color=INK, bold=False, font=F, align=PP_ALIGN.LEFT,
         before=0, after=0, line=1.04, first=False):
    """runs: str OR list of (text, overrides-dict)."""
    p = tf.paragraphs[0] if (first and not tf.paragraphs[0].runs) else tf.add_paragraph()
    p.alignment = align
    p.space_before, p.space_after = Pt(before), Pt(after)
    if line:
        p.line_spacing = line
    if isinstance(runs, str):
        runs = [(runs, {})]
    for text, ov in runs:
        r = p.add_run()
        r.text = text
        r.font.name = ov.get("font", font)
        r.font.size = Pt(ov.get("size", size))
        r.font.bold = ov.get("bold", bold)
        r.font.italic = ov.get("italic", False)
        r.font.color.rgb = ov.get("color", color)
    return p


def one(s, x, y, w, h, text, size=11, color=INK, bold=False, font=F,
        align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line=1.04):
    tf = tb(s, x, y, w, h, anchor)
    para(tf, text, size=size, color=color, bold=bold, font=font, align=align, line=line, first=True)
    return tf


def card(s, x, y, w, h, title, body, tcolor=TEAL, tsize=13.5, bsize=11,
         fill=CARD, edge=LINE, bcolor=INK, pad=0.16, stripe=None):
    rrect(s, x, y, w, h, fill, edge)
    if stripe:
        sh(s, x, y, 0.075, h, stripe, None)
    tx, tw = x + pad, w - 2 * pad
    if isinstance(title, str):
        one(s, tx, y + pad - 0.02, tw, 0.3, title, size=tsize, color=tcolor, bold=True)
        ty = y + pad + 0.30
    else:  # list of title lines
        ty = y + pad - 0.02
        for tline in title:
            one(s, tx, ty, tw, 0.3, tline, size=tsize, color=tcolor, bold=True)
            ty += 0.28
    if body:
        tf = tb(s, tx, ty, tw, y + h - ty - pad + 0.1)
        if isinstance(body, str):
            body = [body]
        for i, b in enumerate(body):
            para(tf, b, size=bsize, color=bcolor, after=3.5, first=(i == 0))


def kpi(s, x, y, w, h, num, label, numcolor=TEAL, dark=False):
    rrect(s, x, y, w, h, None if dark else CARD, None if dark else LINE)
    one(s, x, y + h * 0.16, w, 0.55, num, size=30, color=numcolor, bold=True, font=FL,
        align=PP_ALIGN.CENTER)
    one(s, x + 0.05, y + h * 0.16 + 0.5, w - 0.1, 0.3, label.upper(), size=9.5,
        color=FOG2 if dark else MUT, align=PP_ALIGN.CENTER)


def chevrow(s, y, labels, h=0.62, gap=0.0, fill=TEAL_MD, size=8.5, x0=0.6):
    n = len(labels)
    total = 12.133
    cw = (total - gap * (n - 1)) / n
    for i, lab in enumerate(labels):
        c = sh(s, x0 + i * (cw + gap), y, cw, h, fill if i % 2 == 0 else TEAL, None,
               shape=MSO_SHAPE.CHEVRON)
        tf = c.text_frame
        tf.word_wrap = True
        tf.margin_left = Inches(0.12)
        tf.margin_right = Inches(0.05)
        tf.margin_top = tf.margin_bottom = Emu(0)
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        para(tf, lab, size=size, color=WHITE, bold=True, align=PP_ALIGN.CENTER, line=0.95, first=True)


def pill(s, x, y, w, h, title, body, fill=CARD, edge=LINE, tcolor=INK, tsize=10.5, bsize=9):
    rrect(s, x, y, w, h, fill, edge, radius=0.16)
    tf = tb(s, x + 0.1, y + 0.08, w - 0.2, h - 0.16, MSO_ANCHOR.MIDDLE)
    para(tf, title, size=tsize, color=tcolor, bold=True, align=PP_ALIGN.CENTER, line=1.0, first=True)
    if body:
        para(tf, body, size=bsize, color=MUT, align=PP_ALIGN.CENTER, before=1.5, line=1.0)


def arrow(s, x, y, color=ACCENT, w=0.18, h=0.14, down=False):
    shp = MSO_SHAPE.DOWN_ARROW if down else MSO_SHAPE.RIGHT_ARROW
    sh(s, x, y, w, h, color, None, shape=shp)


PAGE = [0]


def header(s, kicker, title, tsize=27):
    PAGE[0] += 1
    one(s, 0.6, 0.42, 12.13, 0.24, kicker.upper(), size=10.5, color=ACCENT_DK, bold=True)
    one(s, 0.6, 0.66, 12.13, 0.55, title, size=tsize, color=INK, bold=True, font=FL)
    sh(s, 0.6, 1.28, 0.85, 0.045, ACCENT)


def footer(s, note=None):
    one(s, 0.6, 7.12, 9.0, 0.22, note or "Cheppu  ·  Product & Engineering Review  ·  December 2026",
        size=8.5, color=MUT)
    one(s, 11.9, 7.12, 0.83, 0.22, str(len(prs.slides._sldIdLst)), size=8.5, color=MUT, align=PP_ALIGN.RIGHT)


def band(s, y, h, text, size=13.5, fill=TEAL, color=WHITE, bold=True, align=PP_ALIGN.CENTER,
         italic=False, x=0.6, w=12.133):
    rrect(s, x, y, w, h, fill, None, radius=0.14)
    tf = tb(s, x + 0.25, y + 0.06, w - 0.5, h - 0.12, MSO_ANCHOR.MIDDLE)
    para(tf, [(text, {})], size=size, color=color, bold=bold, align=align, line=1.0, first=True)
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.italic = italic


def layerlabel(s, y, text):
    one(s, 0.6, y, 6.0, 0.2, text.upper(), size=8.5, color=MUT, bold=True)


# ================================================================ 1 · title
s = slide()
sh(s, 0, 0, 13.333, 7.5, TEAL_DK)
sh(s, 0, 7.34, 13.333, 0.16, ACCENT)
logo = rrect(s, 0.6, 0.7, 0.85, 0.85, ACCENT, None, radius=0.18)
tfl = logo.text_frame
tfl.word_wrap = False
tfl.vertical_anchor = MSO_ANCHOR.MIDDLE
tfl.margin_left = tfl.margin_right = tfl.margin_top = tfl.margin_bottom = Emu(0)
para(tfl, "చె", size=26, color=WHITE, bold=True, align=PP_ALIGN.CENTER, first=True)
one(s, 1.62, 0.88, 8.0, 0.4, "CHEPPU  ·  CITIZEN SERVICES, VOICE FIRST", size=11, color=ACCENT, bold=True)

one(s, 0.58, 2.02, 11.5, 1.3, "Cheppu", size=66, color=WHITE, bold=True, font=FL, line=1.0)
one(s, 0.62, 3.18, 11.8, 0.5, "The voice-first government assistant for rural India",
    size=22, color=WHITE, font=FL)
one(s, 0.62, 3.78, 11.8, 0.4,
    "Speak in your own language — get the official form, filled, delivered and tracked.",
    size=14, color=FOG)
sh(s, 0.62, 4.5, 2.2, 0.045, ACCENT)

stats = [("11", "Languages"), ("81", "Official forms"), ("5", "Citizen channels"), ("406", "Automated tests")]
for i, (n, l) in enumerate(stats):
    x = 0.62 + i * 3.1
    one(s, x, 5.32, 2.9, 0.62, n, size=34, color=WHITE, bold=True, font=FL, line=1.0)
    one(s, x, 5.94, 2.9, 0.3, l.upper(), size=10.5, color=FOG2)
    if i:
        sh(s, x - 0.25, 5.42, 0.012, 0.72, RGBColor(0x2A, 0x55, 0x4E))

one(s, 0.62, 6.85, 11.8, 0.3,
    "FastAPI  ·  React  ·  Neon Postgres + pgvector  ·  Gemini  ·  Sarvam  ·  48 merged pull requests",
    size=10.5, color=FOG2)

# ================================================================ 2 · problem
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "The problem", "The last mile of government service is silent")
probs = [
    ("They cannot read the form",
     "India's adult literacy is about 77% (NSO 2017-18). One in four adults cannot fill a "
     "printed application without someone's help."),
    ("The office is far, the queue is long",
     "A single certificate can cost a day of travel and repeated visits — often to hear that "
     "one document is missing."),
    ("Eleven languages, one counter",
     "Forms, notices and eligibility rules assume the citizen reads whichever language they "
     "happen to be printed in."),
    ("Dependence, not privacy",
     "Elders rely on neighbours, agents or touts to speak for them. Their problems become "
     "public property at the counter."),
]
for i, (t, b) in enumerate(probs):
    x = 0.6 + (i % 2) * 6.19
    y = 1.55 + (i // 2) * 1.98
    card(s, x, y, 5.94, 1.84, t, [b], tcolor=INK, bsize=11.5, stripe=ACCENT if i == 0 else TEAL)
band(s, 5.62, 0.72, "Access to a government service should not depend on literacy, distance or luck.",
     size=14.5, italic=True)
footer(s)

# ================================================================ 3 · solution
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "The solution", "One warm voice conversation, from spoken problem to tracked request")
left = [
    ("Cheppu listens.", " The citizen describes the problem aloud — in their own language, at their own pace."),
    ("Cheppu asks only what the form needs.", " Each question is spoken once, confirmed once, never repeated."),
    ("Cheppu produces the official PDF.", " The exact government form — filled, printable, sent over WhatsApp."),
    ("The office stays in control.", " Departments, SLAs, questions and limits are edited by staff, without a deploy."),
]
tf = tb(s, 0.6, 1.72, 6.35, 3.9)
for i, (lead, rest) in enumerate(left):
    para(tf, [("▸ ", {"color": ACCENT, "bold": True}), (lead, {"bold": True, "color": INK}),
              (rest, {"color": INK})], size=13, after=13, line=1.12, first=(i == 0))
one(s, 0.6, 5.55, 6.35, 0.3, "A request started anywhere finishes like any other — one engine, one record.",
    size=11, color=MUT, font=FL)

kpis = [("11", "Languages"), ("18", "Service categories"), ("81", "Official PDF forms"),
        ("132", "API endpoints"), ("406", "Automated tests"), ("48", "Merged PRs")]
for i, (n, l) in enumerate(kpis):
    x = 7.25 + (i % 3) * 1.92
    y = 1.72 + (i // 3) * 1.62
    kpi(s, x, y, 1.82, 1.5, n, l)

chevrow(s, 6.05, ["Speak", "Cheppu fills the form", "Office tracks the case", "Citizen gets WhatsApp + status"],
        h=0.66, size=11)
footer(s)

# ================================================================ 4 · channels
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "Reach", "Five channels, one conversation engine")
chans = [
    ("KIOSK AT THE OFFICE", "Voice-first for citizens who cannot read or write. Language chosen at each "
     "visit; “+ New” wipes the previous visitor. One warm, unhurried voice."),
    ("PHONE HELPLINE", "+91 79658 63004. A Sarvam voice agent speaks the whole flow; callers check "
     "status by their CH- reference, no reading needed."),
    ("WHATSAPP", "Chat by text or voice note in any supported language. The finished PDF is delivered "
     "in-chat; undelivered letters become signed links."),
    ("PUBLIC WEBSITE", "Eleven languages, services grouped by office, meetings and notices, /track "
     "progress by mobile and reference."),
    ("GUIDED FORMS PAGE", "Describe the problem in any language; the best-matching official form is "
     "picked, its fields filled, the PDF downloaded."),
]
w = (12.133 - 4 * 0.22) / 5
for i, (t, b) in enumerate(chans):
    card(s, 0.6 + i * (w + 0.22), 1.62, w, 3.6, t, [b], tcolor=TEAL, tsize=11.5, bsize=10.5)
band(s, 5.5, 0.7, "Every channel shares the same catalog, eligibility rules and record — nothing is entered twice.",
     size=13, italic=True)
footer(s)

# ================================================================ 5 · architecture
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "How it works", "A layered system that degrades gracefully")

layerlabel(s, 1.44, "Channels")
for i, t in enumerate(["Kiosk", "Website", "Phone line", "WhatsApp", "Forms page"]):
    pill(s, 0.6 + i * 2.42, 1.66, 2.32, 0.44, t, None, fill=CHIP, edge=LINE, tcolor=TEAL_MD)
arrow(s, 6.55, 2.18, down=True)

layerlabel(s, 2.36, "Conversation brain — LangGraph planner, one state machine")
rrect(s, 0.6, 2.58, 12.133, 0.92, CARD, LINE)
for i, t in enumerate(["Classifier", "Extractor", "Confirmer", "Question agent", "Drafter"]):
    pill(s, 0.85 + i * 2.37, 2.83, 2.22, 0.42, t, None, fill=CHIP, edge=None, tcolor=TEAL_MD)
arrow(s, 6.55, 3.56, down=True)

layerlabel(s, 3.72, "AI providers — fallback chains, cooldowns, browser speech as last resort")
prov = [("Gemini Live", "Full-duplex voice: te · hi · ta · kn · ml · en"),
        ("Gemini LLM", "Drafting, extraction, form reading, embeddings"),
        ("Sarvam", "STT and TTS for all 11 languages")]
for i, (t, b) in enumerate(prov):
    pill(s, 0.6 + i * 4.13, 3.94, 3.93, 0.66, t, b, fill=CARD, edge=LINE, tcolor=INK, tsize=11, bsize=9)
arrow(s, 6.55, 4.66, down=True)

layerlabel(s, 4.82, "Data & memory")
data = [("Neon Postgres", "Submissions, cases, households, calls"),
        ("pgvector RAG", "Official documents, hybrid keyword + vector"),
        ("Neon Auth", "Admin sign-in and roles")]
for i, (t, b) in enumerate(data):
    pill(s, 0.6 + i * 4.13, 5.04, 3.93, 0.66, t, b, fill=CARD, edge=LINE, tcolor=INK, tsize=11, bsize=9)
arrow(s, 6.55, 5.76, down=True)

layerlabel(s, 5.92, "Outputs")
for i, t in enumerate(["Filled official PDF", "WhatsApp delivery", "Print at the kiosk", "Tracked case + SLA"]):
    pill(s, 0.6 + i * 3.07, 6.14, 2.97, 0.46, t, None, fill=CHIP, edge=LINE, tcolor=TEAL_MD, tsize=10)
footer(s)

# ================================================================ 6 · journey
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "Experience", "A conversation that never wastes the citizen's words")
chevrow(s, 1.58, ["DESCRIBE", "CONFIRM TYPE", "COLLECT", "CONFIRM VALUES", "SUMMARY", "DRAFT", "REVIEW", "DONE"],
        h=0.58, size=8.5)
one(s, 0.6, 2.32, 12.13, 0.28,
    "Every step is spoken. Names, places and numbers are read back and confirmed before they are used.",
    size=11.5, color=MUT, align=PP_ALIGN.CENTER)

principles = [
    ("The problem comes first",
     "Every fact in the first sentence is captured and read back once. Nothing already answered is asked again."),
    ("“I don't know” is always allowed",
     "On eligibility questions it never counts against the citizen — the office checks it later."),
    ("Household memory",
     "Up to 4 members are saved per mobile number. Details prefill; the citizen only confirms them aloud."),
    ("Voice commands",
     "Repeat, go back, restart, stop, or “delete my data” — in every supported language."),
]
for i, (t, b) in enumerate(principles):
    x = 0.6 + (i % 2) * 6.19
    y = 2.82 + (i // 2) * 1.62
    card(s, x, y, 5.94, 1.5, t, [b], tcolor=INK, tsize=12.5, bsize=11)

rrect(s, 0.6, 6.12, 12.133, 0.62, RGBColor(0xFD, 0xF2, 0xE3), LINE)
sh(s, 0.6, 6.12, 0.075, 0.62, ACCENT, None)
tf = tb(s, 0.95, 6.18, 11.6, 0.5, MSO_ANCHOR.MIDDLE)
para(tf, [("Immediate danger is heard first: ", {"bold": True, "color": ACCENT_DK}),
          ("Cheppu advises calling 112 before any form, and files the request as urgent.",
           {"color": INK})], size=12, first=True)
footer(s)

# ================================================================ 7 · forms catalog
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "Coverage", "81 official forms, ready to fill by voice")
facts = [
    ("79 MeeSeva application PDFs fetched from tgmf.in", " — the rural Telangana catalog, filed per service folder."),
    ("The form agent reads each PDF once", " — Gemini extracts every field, its position on the page, and keywords in 11 languages."),
    ("Indexed means askable", " — each form becomes a request type the kiosk, phone and website understand."),
    ("Cheap to keep current", " — forms are cached by file hash; only a changed PDF is re-read. Indexing auto-resumes."),
    ("The menu stays calm", " — 7 core services on the kiosk; the deep catalog is reached by describing the problem."),
]
tf = tb(s, 0.6, 1.66, 6.5, 4.6)
for i, (lead, rest) in enumerate(facts):
    para(tf, [("▸ ", {"color": ACCENT, "bold": True}), (lead, {"bold": True, "color": INK}),
              (rest, {"color": INK})], size=12, after=11, line=1.1, first=(i == 0))

cats = [("Land records", 24), ("Caste", 12), ("Birth & death", 10), ("Other certificates", 8),
        ("Police", 4), ("Labour", 4), ("Income", 3), ("Pension", 3), ("Scholarship", 3),
        ("Food security", 3), ("Employment", 3), ("Housing · Job · Residence", 4)]
one(s, 7.35, 1.55, 5.4, 0.26, "CATALOG BY CATEGORY (PDFS)", size=9, color=MUT, bold=True)
cw = (5.38 - 2 * 0.14) / 3
for i, (name, n) in enumerate(cats):
    x = 7.35 + (i % 3) * (cw + 0.14)
    y = 1.86 + (i // 3) * 0.86
    rrect(s, x, y, cw, 0.76, CARD, LINE, radius=0.12)
    one(s, x, y + 0.08, cw, 0.34, str(n), size=17, color=TEAL, bold=True, align=PP_ALIGN.CENTER, font=FL)
    one(s, x + 0.04, y + 0.42, cw - 0.08, 0.3, name, size=8.5, color=MUT, align=PP_ALIGN.CENTER, line=0.9)

rrect(s, 0.6, 6.12, 12.133, 0.62, CHIP, None)
tf = tb(s, 0.95, 6.18, 11.6, 0.5, MSO_ANCHOR.MIDDLE)
para(tf, [("Indic script shapes correctly in the filled PDF", {"bold": True, "color": TEAL_MD}),
          (" (fillable boxes or drawn overlay). Anything unanswered stays blank for the office to fill by hand.",
           {"color": INK})], size=12, first=True)
footer(s)

# ================================================================ 8 · admin portal
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "The office console", "One screen for the whole office")
adm = [
    ("Grievance cases", "Auto department routing (sewage, potholes, leaks…), officer assignment, "
     "completeness checks, rejection reasons, full history. 21-day CPGRAMS-aligned SLA."),
    ("Front desk", "Daily tokens (A-01…), spoken commands like “call next” or “send A-7 to Tahsildar”, "
     "office handoffs, long-wait alerts — data-changing commands confirm before running."),
    ("Citizens & campaigns", "Every visit remembered: who could not apply and why. When limits change, "
     "draft campaigns are prepared — nobody is called until an admin approves."),
    ("Knowledge base", "Official circulars and checklists indexed for hybrid RAG. The question tester "
     "shows exactly which passages each answer used."),
    ("AI models", "Choose the model per job — answers, drafting, speech, embeddings — rotate keys, set "
     "prices. Changes apply live, without a restart."),
    ("WhatsApp & meetings", "Citizen inbox with team replies and formatted templates; meetings with "
     "agendas, indexed so citizens can ask about them by voice."),
]
w = (12.133 - 2 * 0.22) / 3
for i, (t, b) in enumerate(adm):
    x = 0.6 + (i % 3) * (w + 0.22)
    y = 1.58 + (i // 3) * 2.36
    card(s, x, y, w, 2.2, t, [b], tcolor=INK, tsize=13, bsize=10.5, stripe=TEAL)
one(s, 0.6, 6.32, 12.13, 0.3,
    "70 admin API endpoints  ·  Neon Auth sign-in  ·  every setting editable without a deploy",
    size=11, color=MUT, align=PP_ALIGN.CENTER)
footer(s)

# ================================================================ 9 · admin AI assistant
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "AI assistant", "Ask the office's own records — out loud")
flow = [("Speak or type", None), ("Sarvam STT", None), ("RAG over Postgres", "admin namespace"),
        ("Grounded answer", "+ exact SQL counts"), ("Sarvam reads it aloud", None)]
fw = (12.133 - 4 * 0.34) / 5
for i, (t, b) in enumerate(flow):
    pill(s, 0.6 + i * (fw + 0.34), 1.6, fw, 0.78, t, b, fill=CARD, edge=LINE, tcolor=INK, tsize=10.5, bsize=9)
    if i:
        arrow(s, 0.6 + i * (fw + 0.34) - 0.27, 1.92)

feats = [
    ("Answers only from office records",
     "Submissions, calls and WhatsApp questions. Anything else — general knowledge, code, small talk — "
     "gets one refusal line. Verified live: “What is the capital of France?” is refused."),
    ("Exact numbers, never guessed",
     "Live SQL counts (open, received, in progress) ride along with every question; the model may not "
     "invent or round a number."),
    ("Hands-free by design",
     "Ask with the mic; every answer is spoken automatically by Sarvam — with per-reply replay and mute."),
    ("Private by isolation",
     "The assistant's vector index lives in a separate “admin:” namespace, filtered out of anything "
     "citizens can retrieve."),
]
for i, (t, b) in enumerate(feats):
    x = 0.6 + (i % 2) * 6.19
    y = 2.72 + (i // 2) * 1.72
    card(s, x, y, 5.94, 1.58, t, [b], tcolor=INK, tsize=12.5, bsize=10.5)

one(s, 0.6, 6.2, 12.13, 0.3,
    "Draggable anywhere on screen  ·  remembers its position  ·  shares the dictation language",
    size=11, color=MUT, align=PP_ALIGN.CENTER)
footer(s)

# ================================================================ 10 · privacy & reliability
s = slide()
sh(s, 0, 0, 13.333, 7.5, BG)
header(s, "Trust", "Private by design, reliable on the weakest network day")

rrect(s, 0.6, 1.55, 5.94, 5.15, CARD, LINE)
one(s, 0.82, 1.75, 5.5, 0.35, "PRIVACY BY DESIGN", size=12.5, color=TEAL, bold=True)
priv = [
    "Letters, answers and saved profiles are encrypted at rest (DATA_KEY).",
    "Aadhaar, bank and OTP-like numbers are redacted before storage.",
    "Voice audio is processed in memory and never stored.",
    "“Delete my data”, said aloud, removes the conversation, the visit record and the submissions.",
    "Undeliverable PDFs become signed links, valid for 7 days.",
]
tf = tb(s, 0.82, 2.2, 5.5, 4.3)
for i, b in enumerate(priv):
    para(tf, [("✓ ", {"color": TEAL, "bold": True}), (b, {"color": INK})], size=11.5, after=10, line=1.12,
         first=(i == 0))

rrect(s, 6.79, 1.55, 5.94, 5.15, CARD, LINE)
one(s, 7.01, 1.75, 5.5, 0.35, "RELIABILITY & QUALITY", size=12.5, color=ACCENT_DK, bold=True)
rel = [
    "406 automated tests across 41 suites — conversation, fallback, privacy, cases.",
    "Grounded-answer quality: 40 of 40 cases pass (target 90%) in English, Telugu and Hindi; median 1.6 s.",
    "Three providers back each other up, with cooldown before retry; browser speech is the last resort.",
    "CI runs the backend suite and the frontend build on every push.",
    "A scripted-conversation score must stay above 8/10 in all ten areas, or the build fails.",
]
tf = tb(s, 7.01, 2.2, 5.5, 4.3)
for i, b in enumerate(rel):
    para(tf, [("✓ ", {"color": ACCENT_DK, "bold": True}), (b, {"color": INK})], size=11.5, after=10, line=1.12,
         first=(i == 0))
footer(s)

# ================================================================ 11 · status & roadmap
s = slide()
sh(s, 0, 0, 13.333, 7.5, TEAL_DK)
sh(s, 0, 7.34, 13.333, 0.16, ACCENT)
one(s, 0.6, 0.55, 12.13, 0.24, "STATUS & NEXT STEPS", size=10.5, color=ACCENT, bold=True)
one(s, 0.6, 0.8, 12.13, 0.62, "Ready for the pilot", size=32, color=WHITE, bold=True, font=FL, line=1.0)
sh(s, 0.6, 1.45, 0.85, 0.045, ACCENT)

rrect(s, 0.6, 1.85, 5.94, 4.35, RGBColor(0x0A, 0x40, 0x3B), RGBColor(0x2A, 0x55, 0x4E))
one(s, 0.86, 2.08, 5.5, 0.3, "WHERE WE STAND TODAY", size=12, color=FOG, bold=True)
now = [
    "48 merged pull requests — every feature code-reviewed and CI-tested.",
    "Live environment healthy: Gemini, Sarvam and Neon Postgres all green.",
    "33 of 79 MeeSeva forms indexed; the rest auto-index in the background.",
    "Kiosk journey, phone line, WhatsApp and the admin assistant verified end-to-end.",
]
tf = tb(s, 0.86, 2.5, 5.5, 3.5)
for i, b in enumerate(now):
    para(tf, [("✓ ", {"color": ACCENT, "bold": True}), (b, {"color": WHITE})], size=12, after=11, line=1.15,
         first=(i == 0))

rrect(s, 6.79, 1.85, 5.94, 4.35, RGBColor(0x0A, 0x40, 0x3B), RGBColor(0x2A, 0x55, 0x4E))
one(s, 7.05, 2.08, 5.5, 0.3, "WHAT COMES NEXT", size=12, color=FOG, bold=True)
nxt = [
    "The office's real village, mandal and district list — replacing 8 demo entries.",
    "A pilot kiosk at the gram panchayat, with staff at the front-desk console.",
    "Paid API keys before real citizens use it (free tiers may train on data).",
    "Optional: live video officer (LemonSlice + LiveKit); urban GHMC catalog.",
]
tf = tb(s, 7.05, 2.5, 5.5, 3.5)
for i, b in enumerate(nxt):
    para(tf, [("▸ ", {"color": ACCENT, "bold": True}), (b, {"color": WHITE})], size=12, after=11, line=1.15,
         first=(i == 0))

tf = tb(s, 0.6, 6.55, 12.13, 0.5, MSO_ANCHOR.MIDDLE)
para(tf, "Cheppu is ready to speak with the people the system never heard.",
     size=17, color=WHITE, bold=True, align=PP_ALIGN.CENTER, first=True)

out = Path(__file__).resolve().parents[2] / "docs" / "Cheppu-Product-Review.pptx"
out.parent.mkdir(exist_ok=True)
prs.save(str(out))
print("slides:", len(prs.slides._sldIdLst))
print("saved:", out)
