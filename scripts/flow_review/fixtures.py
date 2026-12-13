"""Reuse existing browser assertions; photograph provider-dependent states with explicit fixture labels."""
from pathlib import Path
import sys
from capture import BASE, ROOT, shot

MODE = "Built frontend with intercepted synthetic API/provider responses; no external delivery"
specs = [
    ("frontend/tests/quality-browser.py", [
        ('expect(page.get_by_text("Human-reviewed correctness:", exact=False)).to_contain_text("Not reviewed")', "50-quality-unreviewed", "Quality: unreviewed conversation", "Answered does not mean correct. Human-reviewed correctness has its own denominator."),
        ('expect(page.get_by_role("heading", name="Where to check missing information")).to_be_visible()', "51-quality-evidence", "Quality: investigate a missing answer", "Inspect the returned answer, retrieved excerpts, model timings and source leads before reviewing."),
        ('page.get_by_label("Correct answer", exact=True).fill("Counter A.")', "52-quality-review", "Quality: evidence-backed correction", "Add an official source link and verified excerpt. Saving a review does not publish knowledge."),
        ('page.get_by_label("Expected facts, one per line").fill("The test office is at Counter A.")', "53-quality-case", "Quality: approve a regression case", "After verifying a turn, specify the expected facts to test future answers."),
        ('expect(page.locator("summary").filter(has_text="1/1 passed (100%)")).to_be_visible()', "54-quality-evaluation", "Quality: evaluation result", "Illustrative fixture result only: this 1/1 display is not a new live benchmark. The separately recorded live benchmark used 40 cases."),
        ('assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Quality page overflows mobile viewport"', "55-quality-mobile", "Quality: mobile evaluation", "The existing browser test asserts no horizontal overflow at 390 px."),
        ('expect(page.locator(".chat-answer")).to_have_count(2)', "56-mobile-followup", "Mobile chat: follow-up context", "The browser test verifies the same conversation ID and prior-turn history reach the API."),
        ('assert removed == [sent[0]["conversation_id"]]', "57-mobile-delete", "Mobile chat: deletion confirmation", "The browser test verifies deletion targets the current conversation and clears the visible chat.")]),
    ("deploy/aws/test_ui.py", [
        ("expect(page.get_by_role('heading', name='WhatsApp connection')).to_be_visible()", "60-whatsapp-connect", "WhatsApp: connection setup", "Linking requires the office's authorized WhatsApp account; this run uses fixtures."),
        ("expect(page.get_by_role('alert').filter(has_text='Evolution is unavailable').first).to_be_visible()", "61-whatsapp-connect-error", "WhatsApp: provider unavailable", "The UI exposes the failure and retains a recovery action. No real QR code was used."),
        ("expect(page.get_by_role('log')).to_contain_text('Ravi asks about the village meeting.')", "62-whatsapp-inbox", "WhatsApp: select a citizen", "Search and open one conversation. Tests also check that late results cannot show a different citizen's messages."),
        ("expect(page.locator('.wa-preview li')).to_have_count(2)", "63-whatsapp-template", "WhatsApp: template preview", "Insert a language-specific template, edit the text and inspect its formatting before sending."),
        ("expect(page.get_by_role('button', name='Resume assistant')).to_be_visible()", "64-whatsapp-team", "WhatsApp: team takeover", "The simulated reply appears in history and the UI offers Resume assistant. No real message was sent."),
        ("expect(reply).to_have_value('Keep this draft after a network failure')", "65-whatsapp-retry", "WhatsApp: uncertain send outcome", "A failed/uncertain send preserves the draft and offers a status check to avoid duplicate messages."),
        ("page.screenshot(path=str(Path(tempfile.gettempdir()) / 'cheppu-inbox-mobile.png'), full_page=True)", "66-whatsapp-mobile", "WhatsApp: mobile conversation", "The mobile layout keeps the conversation readable and allows returning to the citizen list."),
        ("expect(page.get_by_role('heading', name='Conversation unavailable')).to_be_visible()", "67-whatsapp-deleted", "WhatsApp: deleted conversation", "Stale messages disappear and reply controls are disabled when the conversation no longer exists.")]),
    ("deploy/aws/test_portal.py", [
        ('expect(page.get_by_role("alert")).to_contain_text("could not be loaded")', "70-public-load-error", "Public page: load failure", "A failed API call is shown as an error, not as an empty list; Try again recovers the page."),
        ('expect(page.get_by_text("Review pending repairs", exact=False)).to_be_visible()', "71-meeting-agenda", "Meeting agenda and invitation", "The existing test checks agenda expansion and the generated WhatsApp invitation URL; it does not send the invitation."),
        ('expect(page.get_by_text("No upcoming meeting is listed")).to_be_visible()', "72-public-empty", "Public page: genuine empty state", "An empty successful response is distinguished from a loading failure.")])]

for name, captures in specs:
    source = (ROOT / name).read_text(encoding="utf-8")
    for marker, key, title, detail in captures:
        assert marker in source, marker
        source = source.replace(marker, marker + f"\n    shot(page, {key!r}, {title!r}, {detail!r}, {MODE!r})", 1)
    sys.argv = [str(ROOT / name), BASE]
    exec(compile(source, str(ROOT / name), "exec"), {"__name__": "__main__", "__file__": str(ROOT / name), "shot": shot})
