"""Admin-uploaded PDF forms: AI field detection, registration as a voice request type, and filling.

A template becomes request type "tpl_<id>": the planner, classifier, extractor and question agents use it like the
built-in types. Values are drawn with Playwright on top of the original PDF (bundled Noto fonts, so Indic text shapes
correctly; plain PDF form filling cannot shape Telugu), then merged page by page with pypdf.
"""
import base64
import io
import json
import logging
import re
from datetime import date

from jinja2 import Template
from pydantic import BaseModel, field_validator, model_validator

from app import config
from app.graph.state import Letter
from app.services import i18n, store

log = logging.getLogger("cheppu.templates")
PREFIX = "tpl_"
KINDS = {"name", "place", "number", "phone", "free"}
PLACE_KEYS = {"village", "mandal", "district"}  # only these get village matching; other places are free text
# Shared keys let a saved household member pre-fill any form that asks the same thing.
STANDARD_KEYS = ["mobile", "applicant_name", "father_or_husband_name", "date_of_birth", "age", "gender", "village", "mandal",
                 "district", "address", "pincode", "occupation", "caste", "religion", "ration_card_number", "survey_number",
                 "since_when", "description"]
MAX_PAGES = 4


# ---- analysis -----------------------------------------------------------

def _pages(pdf: bytes) -> list[tuple[float, float, bytes]]:
    """(width_pt, height_pt, PNG) per page, rendered for the vision model."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    out = []
    for i in range(min(len(doc), MAX_PAGES)):
        page = doc[i]
        w, h = page.get_size()
        buf = io.BytesIO()
        page.render(scale=1.5).to_pil().save(buf, format="PNG")
        out.append((w, h, buf.getvalue()))
    return out


def _acro_fields(pdf: bytes) -> list[dict]:
    """Fillable text fields with exact boxes (top-left origin, points)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    out = []
    for p, page in enumerate(reader.pages[:MAX_PAGES]):
        h = float(page.mediabox.height)
        for a in page.get("/Annots") or []:
            a = a.get_object()
            parent = a.get("/Parent").get_object() if a.get("/Parent") else {}
            if a.get("/Subtype") != "/Widget" or a.get("/FT", parent.get("/FT")) != "/Tx":
                continue
            name = a.get("/T") or parent.get("/T")
            if not name or "/Rect" not in a:
                continue
            x0, y0, x1, y1 = (float(v) for v in a["/Rect"])
            out.append({"acro_name": str(name), "page": p, "box": [min(x0, x1), h - max(y0, y1), abs(x1 - x0), abs(y1 - y0)]})
    return out


class _Field(BaseModel):
    key: str
    kind: str
    label_en: str = ""
    question_en: str = ""
    example: str = ""
    personal: bool = False
    page: int = 0
    # One box [ymin, xmin, ymax, xmax] on a 0-1000 scale, or a LIST of boxes when the form has several
    # bordered cells for this field (10 boxes for a mobile number, 8 for a DD/MM/YYYY date, one empty
    # box after each printed option). Lists of boxes come with `options`, in the same order.
    box_2d: list[float] | list[list[float]] | None = None
    options: list[str] = []
    acro_name: str | None = None
    label: str = ""  # ponytail: some models answer label/question instead of the _en names
    question: str = ""

    @model_validator(mode="after")
    def _names(self) -> "_Field":
        self.label_en = self.label_en or self.label or self.question_en or self.question or self.key
        self.question_en = self.question_en or self.question or self.label_en
        return self

    @field_validator("box_2d", mode="before")
    @classmethod
    def _one_box_becomes_a_list(cls, v):
        """Accept [ymin, xmin, ymax, xmax] or [[...], [...]]; the rest of the code only handles lists."""
        if v is None or (v and isinstance(v[0], (int, float))):
            return None if v is None else [v]
        return v


class _Analysis(BaseModel):
    title: str
    office: str = ""
    documents: list[str] = []
    form_lang: str = "en-IN"
    description: str = ""
    fields: list[_Field]


def _gemini_json(parts: list[dict], schema: type[BaseModel], timeout: float = 90) -> BaseModel:
    from app.services.llm import gemini_generate

    # Tell the model the exact schema (like llm.json_call does): responseMimeType alone is not
    # enough, models drift to their own key names otherwise.
    schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    parts = list(parts)
    parts[0] = {**parts[0], "text": parts[0].get("text", "") + f"\n\nReply with ONLY one JSON object matching this JSON schema, no prose:\n{schema_hint}"}
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    out = gemini_generate(config.GEMINI_DRAFT_MODELS, body, timeout=timeout)
    text = "".join(p.get("text", "") for p in out if not p.get("thought"))
    m = re.search(r"\{", text)  # raw_decode ignores prose or extra objects around the JSON
    obj = json.JSONDecoder().raw_decode(text[m.start():])[0] if m else json.loads(text)
    return schema.model_validate(obj)


def analyze(pdf: bytes, title_hint: str = "") -> dict:
    """PDF bytes -> template data (fields with boxes in points, translations). Raises on failure."""
    pages = _pages(pdf)
    acro = _acro_fields(pdf)
    prompt = (
        "This is a blank Indian government application form (for MRO/Tahsildar, MAO, MPDO, panchayat or similar). "
        "A rural citizen will fill it by voice. List every blank the citizen must fill, in reading order.\n"
        f"Use these keys when the meaning matches: {', '.join(STANDARD_KEYS)}. Otherwise invent a short snake_case key.\n"
        "kind: name (a person's name), place (village/mandal/district only), number, phone (mobile number), free (anything else, dates too).\n"
        "Skip blanks for Aadhaar, bank account, IFSC, OTP, signature, thumb impression, photo and office-use-only areas: "
        "those are filled by hand at the office.\n"
        "question_en: one short, polite spoken question that a person with little schooling understands.\n"
        "personal: true for details about the person that stay the same across forms (name, father/husband name, date of birth, "
        "gender, address, village, caste, occupation); false for details about this one request.\n"
        "page: 0-based page index. Identify the exact place where the answer is written, box by box:\n"
        "- box_2d is a LIST of boxes, each [ymin, xmin, ymax, xmax] on a 0-1000 scale of that page.\n"
        "- One empty blank: a list with ONE box. A row of bordered cells (a 10-box mobile number, a DD/MM/YYYY date\n"
        "  made of 8 boxes, bank account cells): a box PER CELL, left to right — count them and give every one.\n"
        "- A row of printed options each followed by an empty box or blank (e.g. Male ☐ Female ☐ Transgender ☐,\n"
        "  SC ☐ ST ☐ BC ☐): one box PER OPTION BLANK, in the same left-to-right order, and set options to the printed\n"
        "  option words in that same order (e.g. options: [\"Male\", \"Female\", \"Transgender\"]).\n"
        "- Boxes must cover ONLY the empty white space where writing goes — never printed words, labels or lines.\n"
        "Also give: title (short form name), description (one or two plain English sentences: what this form is for and who needs it, "
        "from what the form says; used to find the right form from a spoken problem), office (who receives it), documents (attachments the form asks for), "
        "form_lang (the Indian language the form is PRINTED in — judge by the script of the printed labels, not by any "
        "English you can read: Telugu script = te-IN, Hindi = hi-IN, Tamil = ta-IN, Kannada = kn-IN, Malayalam = ml-IN, "
        "Marathi = mr-IN, Gujarati = gu-IN, Bengali = bn-IN, Odia = od-IN, Punjabi = pa-IN; plain English form = en-IN)."
    )
    if title_hint:
        prompt += f"\nThe admin calls this form: {title_hint}"
    if acro:
        prompt += ("\nThe PDF has fillable fields; set acro_name for each blank to one of these names and skip box_2d: "
                   + ", ".join(a["acro_name"] for a in acro))
    parts = [{"text": prompt}] + [{"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}} for _, _, png in pages]
    a: _Analysis = _gemini_json(parts, _Analysis)  # type: ignore[assignment]

    by_name = {x["acro_name"]: x for x in acro}
    fields, seen = [], set()
    for f in a.fields:
        key = re.sub(r"[^a-z0-9_]", "_", f.key.lower()).strip("_") or "field"
        while key in seen:
            key += "_2"
        seen.add(key)
        kind = f.kind if f.kind in KINDS else "free"
        if kind == "place" and key not in PLACE_KEYS:
            kind = "free"
        if key == "mobile":
            kind = "phone"
        box, boxes, page = None, [], f.page
        if f.acro_name in by_name:
            box, page = by_name[f.acro_name]["box"], by_name[f.acro_name]["page"]
            boxes = [box]
        elif f.box_2d and 0 <= f.page < len(pages):
            w, h = pages[f.page][:2]
            page = f.page
            for b in f.box_2d:
                if len(b) != 4:
                    continue
                y0, x0, y1, x1 = b
                boxes.append([x0 / 1000 * w, y0 / 1000 * h, (x1 - x0) / 1000 * w, (y1 - y0) / 1000 * h])
            box = boxes[0] if boxes else None
        fields.append({"key": key, "kind": kind, "label_en": f.label_en, "question_en": f.question_en, "example": f.example,
                       "personal": f.personal or key in ("applicant_name", "village", "mandal", "district"), "page": page,
                       "box": box, "boxes": boxes, "options": f.options[:len(boxes)]})
    data = {"title": a.title or title_hint or "Form", "description": a.description.strip()[:500], "office": a.office, "documents": a.documents,
            "form_lang": a.form_lang if a.form_lang in i18n.LANGS else "en-IN", "fields": fields}
    normalize(data)
    data["i18n"] = translate(data)
    return data


def normalize(data: dict) -> None:
    """Mobile is always asked, and asked first: it loads the household's saved people."""
    if not any(f["key"] == "mobile" for f in data["fields"]):
        data["fields"].insert(0, {"key": "mobile", "kind": "phone", "label_en": "Mobile number",
                                  "question_en": "First, tell me your 10-digit mobile number.", "example": "98480 12345",
                                  "personal": False, "page": 0, "box": None})
    data["fields"].sort(key=lambda f: f["key"] != "mobile")
    for f in data["fields"]:
        if f["key"] == "mobile":
            f["kind"] = "phone"
        elif f["kind"] not in KINDS or (f["kind"] == "place" and f["key"] not in PLACE_KEYS):
            f["kind"] = "free"


class _LangPack(BaseModel):
    title: str
    keywords: list[str]
    fields: dict[str, dict[str, str]]  # key -> {label, question}


class _Translations(BaseModel):
    langs: dict[str, _LangPack]


def translate(data: dict) -> dict:
    """Title, keywords, field labels and spoken questions in every supported language."""
    src = {"title": data["title"], "fields": {f["key"]: {"label": f["label_en"], "question": f["question_en"]} for f in data["fields"]}}
    names = ", ".join(f"{c} ({i18n.pack(c)['name_en']})" for c in i18n.LANGS)
    prompt = (
        f"Translate this voice form into each of these languages: {names}. Use simple spoken words a village elder understands; "
        "keep the questions short and polite. Also give 6-10 keywords per language that a citizen might say when asking for this "
        "form (include common English and local words). Keep the same field keys. Reply JSON: "
        '{"langs": {"te-IN": {"title": "...", "keywords": ["..."], "fields": {"<key>": {"label": "...", "question": "..."}}}, ...}}\n\n'
        + json.dumps(src, ensure_ascii=False)
    )
    t: _Translations = _gemini_json([{"text": prompt}], _Translations, timeout=120)  # type: ignore[assignment]
    out = {}
    for code in i18n.LANGS:
        pk = t.langs.get(code) or t.langs.get("en-IN") or _LangPack(title=data["title"], keywords=[], fields=src["fields"])
        out[code] = {"title": pk.title, "keywords": pk.keywords,
                     "fields": {k: pk.fields.get(k) or src["fields"][k] for k in src["fields"]}}
    return out


# ---- registration as a voice request type -------------------------------

def rkey(tid: str) -> str:
    return PREFIX + tid


def register(tid: str, data: dict) -> None:
    key = rkey(tid)
    en = data["i18n"].get("en-IN", {})
    config.REQUEST_TYPES[key] = {
        "title_te": data["i18n"].get("te-IN", {}).get("title", data["title"]),
        "title_en": data["title"],
        "description_en": data.get("description", ""),
        "keywords": en.get("keywords", []),
        "template_id": tid,
        "source": data.get("source", ""),  # the PDF's file name: a service names its official form by it
        "service": data.get("service", ""),  # the service this form belongs to: same eligibility questions
        "fields": [{"key": f["key"], "kind": f["kind"], "label_en": f["label_en"], "example": f.get("example") or "-", "personal": f.get("personal", False)}
                   for f in data["fields"]],
    }
    for code in i18n.LANGS:
        tr = data["i18n"].get(code) or en
        i18n.pack(code)["types"][key] = {
            "title": tr.get("title", data["title"]),
            "keywords": tr.get("keywords", []),
            "office": data.get("office") or data["title"],
            "documents": data.get("documents", []),
            "subject": data["title"],
            "body": "",
            "fields": {f["key"]: {"label": tr.get("fields", {}).get(f["key"], {}).get("label", f["label_en"]),
                                  "question": tr.get("fields", {}).get(f["key"], {}).get("question", f["question_en"]),
                                  "example": f.get("example") or "-"} for f in data["fields"]},
        }


def unregister(tid: str) -> None:
    key = rkey(tid)
    config.REQUEST_TYPES.pop(key, None)
    for code in i18n.LANGS:
        i18n.pack(code)["types"].pop(key, None)


def load_all() -> None:
    """Register every active template; called at startup."""
    try:
        for t in store.list_templates(active_only=True):
            register(t["id"], t["data"])
    except Exception as e:
        log.warning("could not load templates: %s", e)


def as_letter(c) -> Letter:
    """A finished template form, in the Letter shape the rest of the flow expects (readback, office, documents)."""
    from app.graph.question import summary_text

    tid = config.REQUEST_TYPES[c.request_type]["template_id"]
    rt = i18n.rtype(c.lang, c.request_type)
    name = c.fields.get("applicant_name", "")
    return Letter(date=date.today().strftime("%d-%m-%Y"), from_lines=[name, "", ""], to=rt["office"], subject=rt["title"], body="",
                  enclosures=rt["documents"], signer=name, readback=f"{rt['title']}. {summary_text(c)}", lang=c.lang,
                  template_id=tid, values=dict(c.fields))


def official_form(service: str) -> str | None:
    """Template id of the government form this built-in service hands in ("form" in its service.json), while it is switched on."""
    file = (config.REQUEST_TYPES[service].get("form") or {}).get("file")
    return next((rt["template_id"] for rt in config.REQUEST_TYPES.values()
                 if file and rt.get("template_id") and rt.get("service") == service and rt.get("source") == file), None)


def service_values(service: str, data: dict, answers: dict) -> dict:
    """A service's answers under the field keys of its official form: same key, then the service's own map, then the AI for
    the rest. A blank nobody answered stays empty; nothing is taken from the form's examples."""
    from app.services import form_agent

    to = config.REQUEST_TYPES[service]["form"].get("map", {})  # "" = this form has no blank for that answer
    keys = {f["key"] for f in data["fields"]}
    answers = {k: v for k, v in answers.items() if v and v != "-"}
    values = {to.get(k, k): v for k, v in answers.items() if to.get(k, k) in keys}
    rest = {k: v for k, v in answers.items() if k not in to and k not in keys}
    if rest:
        free = {"fields": [f for f in data["fields"] if f["key"] not in values]}
        values = {**form_agent.map_values(free, rest)["values"], **values}
    for k in keys:  # the same blank printed twice (mandal, mandal_2)
        if k not in values and (first := re.sub(r"(_2)+$", "", k)) in values:
            values[k] = values[first]
    return values


# ---- filling ------------------------------------------------------------

_OVERLAY = Template("""<!doctype html><html><head><meta charset="utf-8"><style>
{% for f in fonts %}@font-face { font-family: "Noto {{ loop.index }}"; src: url(data:font/ttf;base64,{{ f }}) format("truetype"); }
{% endfor %}
@page { size: {{ w }}pt {{ h }}pt; margin: 0; }
html, body { margin: 0; padding: 0; }
.page { position: relative; width: {{ w }}pt; height: {{ h }}pt; overflow: hidden; page-break-after: always; }
.v { position: absolute; display: flex; align-items: center; white-space: nowrap; line-height: 1.3; box-sizing: border-box; padding: 0 .2em; color: #0a2a8a;
     font-family: {% for f in fonts %}"Noto {{ loop.index }}", {% endfor %}"Noto Sans", Arial, sans-serif; }
.v.c { justify-content: center; padding: 0; }
.v span { flex: none; }
.v.wrap { white-space: normal; line-height: 1.15; }
.v.wrap span { flex: 0 1 auto; min-width: 0; overflow-wrap: anywhere; }
</style></head><body>
{% for page in pages %}<div class="page">{% for v in page %}<div class="v{% if v.center %} c{% endif %}" style="left:{{ v.x }}pt;top:{{ v.y }}pt;width:{{ v.w }}pt;height:{{ v.h }}pt;font-size:{{ v.size }}pt"><span>{{ v.text }}</span></div>{% endfor %}</div>
{% endfor %}</body></html>""", autoescape=True)


# Measured in the browser with the real font, so a short name stays large and a long one gets smaller. A value that would
# drop under 7pt on one line wraps instead when its blank is tall enough. Whatever is still too big is scaled: never cut off.
_FIT = """() => {
  const pt = 96 / 72;
  for (const el of document.querySelectorAll('.v')) {
    const span = el.firstElementChild, top = parseFloat(el.style.fontSize);
    const pad = () => parseFloat(getComputedStyle(el).paddingLeft) * 2;
    const fits = () => { const r = span.getBoundingClientRect(); return r.width <= el.clientWidth - pad() + .5 && r.height <= el.clientHeight + .5; };
    const shrink = (low) => { for (let s = top; s >= low; s -= .25) { el.style.fontSize = s + 'pt'; if (fits()) return true; } return false; };
    if (fits() || shrink(Math.min(7, top))) continue;
    if (!el.classList.contains('c') && el.clientHeight >= 14 * pt) {
      el.classList.add('wrap');
      if (shrink(5)) continue;
      el.classList.remove('wrap');
    }
    const r = span.getBoundingClientRect();
    span.style.transformOrigin = el.classList.contains('c') ? 'center center' : 'left center';
    span.style.transform = `scale(${Math.min(1, (el.clientWidth - pad()) / r.width, el.clientHeight / r.height)})`;
  }
}"""


def _transliterate(values: dict, form_lang: str) -> dict:
    """An English form gets values in Latin script (names, places); other forms keep what the citizen said."""
    if form_lang != "en-IN" or not config.USE_LLM or not any(i18n.script_langs(v) for v in values.values()):
        return values

    class Out(BaseModel):
        values: dict[str, str]

    from app.services.llm import json_call

    try:
        got = json_call("Transliterate names and places into English (Latin script); translate other short answers into simple English. "
                        "Keep digits and keys exactly. Never add facts.", json.dumps(values, ensure_ascii=False), Out, max_tokens=800).values
        return {k: got.get(k) or v for k, v in values.items()}
    except Exception as e:
        log.warning("transliteration failed, keeping original script: %s", e)
        return values


def _put(page: list[dict], box: list[float], text: str, center: bool = False) -> None:
    """One value in one blank, at the size its height allows; _FIT shrinks or wraps it once the real width is known."""
    x, y, bw, bh = box
    size = min(11.0, bh * 0.7)
    page.append({"x": round(x + 1, 1), "y": round(y, 1), "w": round(bw, 1), "h": round(bh, 1),
                 "size": round(size, 1), "text": text, "center": center})


def _union(boxes: list[list[float]]) -> list[float]:
    """One box covering all the cells of a row, for values that cannot be split per cell."""
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[0] + b[2] for b in boxes) - min(b[0] for b in boxes),
            max(b[1] + b[3] for b in boxes) - min(b[1] for b in boxes)]


def _option_hit(options: list[str], low: str) -> int | None:
    """Index of the printed option the value picks: exact match first, then the LONGEST partial
    match ("female" must tick Female, not Male — 'male' is a substring of 'female')."""
    for i, o in enumerate(options):
        if o and o == low:
            return i
    partial = [(i, o) for i, o in enumerate(options) if o and (o in low or low in o)]
    return max(partial, key=lambda t: len(t[1]))[0] if partial else None


def layout(data: dict, values: dict, n_pages: int) -> list[list[dict]]:
    """Text boxes per page: each value written where the form expects it.
    Several bordered cells -> one character each (mobile 98765 43210 -> 10 boxes).
    Printed options with a blank each -> a tick in the blank of the matching option; when the
    answer is none of the printed choices, nothing is written (the printed row is left alone).
    Anything else -> the whole value across the field's blank, shrunk to fit."""
    pages: list[list[dict]] = [[] for _ in range(n_pages)]
    for f in data["fields"]:
        v = values.get(f["key"])
        boxes = f.get("boxes") or ([f["box"]] if f.get("box") else [])
        if not v or not boxes or f.get("page", 0) >= n_pages:
            continue
        page = pages[f.get("page", 0)]
        if len(boxes) == 1:
            _put(page, boxes[0], str(v))
            continue
        low = str(v).strip().casefold()
        opts = [o.strip().casefold() for o in (f.get("options") or [])]
        hit = _option_hit(opts, low) if opts else None
        if hit is not None and hit < len(boxes):  # a printed option matches: tick its empty box
            _put(page, boxes[hit], "✓", center=True)
        if opts:
            continue  # ticked, or no printed choice matches: never write words over the printed row
        date_parts = re.split(r"[/.-]", str(v).strip())
        if len(boxes) == len(date_parts) == 3 and all(x.isdigit() for x in date_parts):  # __ / __ / 20__
            if boxes[2][2] < boxes[0][2]:  # narrower than the day: the century is already printed
                date_parts[2] = date_parts[2][-2:]
            for b, part in zip(boxes, date_parts):
                _put(page, b, part, center=True)
            continue
        clean = re.sub(r"[^0-9A-Za-z]", "", str(v))
        if clean and len(clean) == len(boxes):  # digit cells: one character per bordered box
            for b, ch in zip(boxes, clean):
                _put(page, b, ch, center=True)
        else:  # cannot split cleanly: write the value once across the whole row
            _put(page, _union(boxes), str(v))
    return pages


def fill(tid: str, values: dict, pdf: bytes | None = None, data: dict | None = None) -> bytes:
    from playwright.sync_api import sync_playwright
    from pypdf import PdfReader, PdfWriter

    from app.services.pdf import _font_b64

    if pdf is None or data is None:
        t = store.get_template(tid)
        if not t:
            raise ValueError(f"template {tid} not found")
        pdf, data = t["pdf"], t["data"]
    values = {k: v for k, v in values.items() if v and v != "-"}
    values = _transliterate(values, data.get("form_lang", "en-IN"))
    reader = PdfReader(io.BytesIO(pdf))
    w, h = float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height)
    pages = layout(data, values, len(reader.pages))
    fonts = [_font_b64(i18n.FONT_FILES[c]) for c in sorted(i18n.script_langs(" ".join(values.values()))) if c in i18n.FONT_FILES]
    # ponytail: overlay uses page 1's size for every page and ignores /Rotate; fine for the usual portrait forms.
    html = _OVERLAY.render(w=w, h=h, pages=pages, fonts=fonts)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            page.evaluate("document.fonts.ready")
            page.evaluate(_FIT)
            # margin 0 is essential: Playwright's default print margins (~0.4in) shift and squeeze the
            # whole overlay, so every value lands offset from its blank.
            overlay = page.pdf(width=f"{w / 72}in", height=f"{h / 72}in", print_background=True,
                               margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})  # Playwright has no "pt" unit
        finally:
            browser.close()
    over = PdfReader(io.BytesIO(overlay))
    writer = PdfWriter()
    for base in reader.pages:
        writer.add_page(base)
    for i, page in enumerate(writer.pages):  # pypdf 7: merge onto the writer's pages, not the reader's
        if i < len(over.pages):
            page.merge_page(over.pages[i])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
