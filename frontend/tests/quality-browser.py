"""Built-frontend workflow checks with synthetic API responses. Pass the local preview URL."""
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script("localStorage.setItem('site_lang', 'en-IN')")
    errors, sent, removed = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    tid = "a" * 32
    row = {"id": tid, "conversation_id": "portal_" + "b" * 32, "at": 1797120000, "channel": "web", "lang": "en-IN",
           "surface": "citizen_chat", "input_mode": "voice", "question": "Where is the test office?", "answer": "The office will confirm.",
           "outcome": "missing", "review_status": "pending", "review": {}, "history": "", "ms": 1000, "sources": [], "models": []}
    cases, runs = [], []

    def fulfill(route, body, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def api(route):
        path = urlparse(route.request.url).path
        method = route.request.method
        body = {}
        if path == "/api/admin/config":
            body = {"auth_url": "https://auth.example.test/auth"}
        elif path == "/api/admin/me":
            body = {"email": "reviewer@example.test"}
        elif path == "/api/admin/quality":
            body = {"total": 1, "sampled": 1, "truncated": False, "items": [row], "metrics": {"reviewed": int(row["review_status"] == "correct"), "correct": int(row["review_status"] == "correct"), "p50_ms": 1000, "p95_ms": 1000, "outcomes": {"missing": 1}},
                    "gaps": [{"question": row["question"], "count": 1, "turn_id": tid, "reason": "missing", "review_status": row["review_status"]}]}
        elif path == f"/api/admin/quality/turns/{tid}":
            body = {**row, "suggested_sources": [{"url": "https://example.gov.in/test", "title": "Test office notice", "service": "Test office"}]}
        elif path.endswith("/review"):
            data = route.request.post_data_json
            row.update(review_status=data["status"], review=data)
            body = {"saved": True, "published": False}
        elif path == "/api/admin/quality/cases":
            if method == "POST":
                data = route.request.post_data_json
                cases.append({"id": tid, "question": row["question"], "lang": row["lang"], "facts": data["facts"], "evidence": row["review"]["evidence"], "source_url": row["review"]["source_url"]})
                body = {"id": tid}
            else:
                body = {"items": cases}
        elif path == "/api/admin/quality/runs":
            if method == "POST":
                assert route.request.post_data_json["case_ids"] == [tid]
                runs.append({"id": "run", "at": row["at"], "status": "completed", "passed": 1, "total": 1, "pass_rate": 100, "target_met": True, "results": []})
                body = {"id": "run", "status": "running"}
            else:
                body = {"items": runs}
        elif path == "/api/ask":
            sent.append(route.request.post_data_json)
            body = {"answer": "Ask the test office.", "conversation_id": sent[-1]["conversation_id"], "turn_id": tid, "recorded": True}
        elif path.startswith("/api/ask/") and method == "DELETE":
            removed.append(path.rsplit("/", 1)[-1])
            body = {"deleted": True}
        elif path == "/api/meetings":
            body = {"upcoming": [], "past": []}
        elif path == "/api/notices":
            body = {"notices": []}
        elif path == "/api/services":
            body = {"services": []}
        elif path == "/api/forms":
            body = {"forms": []}
        fulfill(route, body)

    page.route("**/api/**", api)
    page.route("https://auth.example.test/**", lambda route: fulfill(route, {"session": {"token": "test", "id": "test"}, "user": {"id": "test", "email": "reviewer@example.test", "emailVerified": True}}))
    base = sys.argv[1].rstrip("/")
    page.goto(base + "/admin/quality")
    expect(page.get_by_role("heading", name="Conversation quality", exact=True)).to_be_visible()
    expect(page.get_by_text("Human-reviewed correctness:", exact=False)).to_contain_text("Not reviewed")
    page.get_by_role("button", name="Missing and incorrect", exact=True).click()
    page.get_by_role("button", name=row["question"], exact=True).click()
    expect(page.get_by_role("heading", name="Where to check missing information")).to_be_visible()
    page.get_by_label("Review status").select_option("correct")
    page.get_by_label("Official source link").fill("https://example.gov.in/test")
    page.get_by_label("Verified evidence excerpt").fill("The test office is at Counter A.")
    page.get_by_label("Correct answer", exact=True).fill("Counter A.")
    page.get_by_role("button", name="Save review", exact=True).click()
    expect(page.get_by_role("heading", name="Turn this question into a regression test")).to_be_visible()
    page.get_by_label("Expected facts, one per line").fill("The test office is at Counter A.")
    page.get_by_role("button", name="Approve and save test case").click()
    expect(page.get_by_label("Expected facts, one per line")).to_have_value("")
    page.get_by_role("button", name="Evaluations", exact=True).click()
    page.locator("summary").filter(has_text=row["question"]).click()
    page.get_by_label("Include in next run").check()
    page.get_by_role("button", name="Run 1 selected cases (maximum 20)", exact=True).click()
    expect(page.locator("summary").filter(has_text="1/1 passed (100%)")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Quality page overflows mobile viewport"
    page.goto(base + "/")
    page.get_by_role("button", name="Chat or speak", exact=True).click()
    expect(page.get_by_text("Text conversations are saved", exact=False)).to_be_visible()
    page.get_by_label("Your question", exact=True).fill("Where is the office?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(1)
    page.get_by_label("Your question", exact=True).fill("And when?")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(2)
    assert sent[0]["conversation_id"] == sent[1]["conversation_id"] and len(sent[1]["history"]) == 1
    page.get_by_role("button", name="Delete saved chat", exact=True).click()
    expect(page.locator(".chat-answer")).to_have_count(0)
    assert removed == [sent[0]["conversation_id"]]
    assert not errors, errors
    output = Path(__file__).resolve().parents[2] / "docs/quality-mobile.png"
    output.parent.mkdir(exist_ok=True)
    page.screenshot(path=str(output), full_page=True)
    browser.close()
print("Quality review, evidence, cases, run status, mobile layout, chat continuity and deletion passed.")
