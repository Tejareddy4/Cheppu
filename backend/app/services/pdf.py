"""Render the letter HTML with Playwright Chromium (bundled Noto Sans Telugu, so conjuncts shape correctly)."""
import base64
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.config import APP_DIR, PDF_DIR
from app.graph.state import Letter

_env = Environment(loader=FileSystemLoader(APP_DIR / "templates"), autoescape=select_autoescape(["html"]))


@lru_cache(maxsize=1)
def _font_b64() -> str:
    return base64.b64encode((APP_DIR / "templates" / "fonts" / "NotoSansTelugu.ttf").read_bytes()).decode()


def render_html(letter: Letter) -> str:
    return _env.get_template("letter.html").render(letter=letter, font_b64=_font_b64())


def make_pdf(session_id: str, letter: Letter) -> Path:
    from playwright.sync_api import sync_playwright

    PDF_DIR.mkdir(parents=True, exist_ok=True)
    out = PDF_DIR / f"{session_id}.pdf"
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
