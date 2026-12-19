"""Render the letter HTML with Playwright Chromium (bundled Noto Sans Telugu, so conjuncts shape correctly)."""
import base64
import logging
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.config import APP_DIR, PDF_DIR
from app.graph.state import Letter
from app.services import i18n

log = logging.getLogger("cheppu.pdf")
_env = Environment(loader=FileSystemLoader(APP_DIR / "templates"), autoescape=select_autoescape(["html"]))


@lru_cache(maxsize=16)
def _font_b64(file: str) -> str:
    return base64.b64encode((APP_DIR / "templates" / "fonts" / file).read_bytes()).decode()


def render_html(letter: Letter) -> str:
    labels = i18n.pack(letter.lang)["letter"]
    # Embed only the fonts for scripts that appear (names may be in another script than the letter).
    text = letter.model_dump_json(exclude={"readback"}) + " ".join(str(v) for v in labels.values())
    fonts = [_font_b64(i18n.FONT_FILES[c]) for c in sorted(i18n.script_langs(text)) if c in i18n.FONT_FILES]
    return _env.get_template("letter.html").render(letter=letter, t=labels, fonts=fonts)


_rendered: dict[str, str] = {}  # session -> letter JSON last rendered. ponytail: per process; a restart renders once more.


def ensure_pdf(session_id: str, letter: Letter) -> bool:
    """Render only when the letter changed. Every reply at DONE lands here, and a Chromium render takes seconds.
    True when it rendered (a new or changed letter)."""
    # Spoken review language can change without changing the printed letter.
    key = letter.model_dump_json(exclude={"readback"})
    if _rendered.get(session_id) == key and (PDF_DIR / f"{session_id}.pdf").exists():
        return False
    make_pdf(session_id, letter)
    if len(_rendered) > 2000:
        _rendered.clear()
    _rendered[session_id] = key
    return True


def make_pdf(session_id: str, letter: Letter) -> Path:
    from playwright.sync_api import sync_playwright

    PDF_DIR.mkdir(parents=True, exist_ok=True)
    out = PDF_DIR / f"{session_id}.pdf"
    if letter.template_id:
        from app.services import templates

        try:
            out.write_bytes(templates.fill(letter.template_id, letter.values))
            return out
        except Exception as e:
            if not letter.body:  # an uploaded form has no letter to fall back on
                raise
            log.warning("could not fill form %s, printing the letter: %s", letter.template_id, e)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.set_content(render_html(letter), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.pdf(path=str(out), format="A4", print_background=True, prefer_css_page_size=True)
        finally:
            browser.close()
    return out
