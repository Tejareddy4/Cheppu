"""Capture existing portal and callback recovery assertions with simulated failures."""
import sys
from capture import BASE, ROOT, shot

MODE = "Local frontend; simulated permission/provider failures and synthetic records; no external delivery"
specs = [
    ("frontend/tests/portal-browser.py", [
        ('expect(page.locator("#citizen-question")).to_be_enabled()', '84-microphone-denied', 'Microphone blocked: typing remains available', 'A simulated permission denial shows recovery guidance and leaves the text box enabled.'),
        ('expect(page.locator("#citizen-question")).to_have_value("Keep this question")', '85-chat-retry', 'Chat request fails without losing the question', 'An injected API failure preserves the typed question. The same test covers cancelling an in-flight reply.'),
        ('page.screenshot(path=str(OUT / "chat-telugu-large.png"))', '86-large-text-telugu', 'Telugu chat with larger text and contrast', 'The browser test checks narrow-screen fit, keyboard focus, Escape, contrast, larger text and late microphone cancellation.')]),
    ("frontend/tests/callback-browser.py", [
        ("assert len(attempts) == 2 and attempts[0]['request_id'] == attempts[1]['request_id']", '87-callback-retry', 'Callback retry keeps the request identity', 'A simulated outage preserves the entered data and reuses the request ID. The retry then receives a real local receipt.'),
        ("page.screenshot(path=str(OUT / 'callback-admin.png'), full_page=True)", '88-callback-resolved', 'Staff resolves a callback request', 'The existing test verifies the staff update and saved note with intercepted private API responses. Telephone links are checked but never opened.')])]

for name, captures in specs:
    source = (ROOT / name).read_text(encoding="utf-8")
    for marker, key, title, detail in captures:
        assert marker in source, marker
        source = source.replace(marker, marker + f"\n    shot(page, {key!r}, {title!r}, {detail!r}, {MODE!r})", 1)
    sys.argv = [str(ROOT / name), BASE]
    exec(compile(source, str(ROOT / name), "exec"), {"__name__": "__main__", "__file__": str(ROOT / name), "shot": shot})
