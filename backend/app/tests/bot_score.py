"""Scores the form conversation out of 10 per area by holding real conversations with it, so a change can be compared with the version before.

    python -m app.tests.bot_score                          this code, on a temporary database, words only (no AI)
    python -m app.tests.bot_score --url http://localhost:8741    a running server, with whatever AI it uses

It stops at the summary, so no request is filed and nothing is sent, and each conversation is deleted at the end.
A score is 10 x the share of checks that passed. It measures what can be checked by a program: voice, tone and accents still need people.
"""
import sys
import time

YES = {"en-IN": "yes", "te-IN": "అవును", "hi-IN": "हाँ"}
FACTS = {"mobile": "9000011111", "applicant_name": "Sarojini Devi", "beneficiary_name": "Ramulu", "village": "Ramapuram", "mandal": "Shankarpally", "district": "Rangareddy",
         "since_when": "for two months", "description": "nothing", "location_detail": "temple street", "survey_number": "123", "income_source": "farming",
         "annual_income": "sixty thousand", "purpose": "scholarship", "household_adults": "Ramulu 40 and Lakshmi 35"}
ELIG = {"pension_type": "widow", "age": "62", "income_ok": "yes", "land_over": "no", "vehicle": "no", "job_or_pension": "no",
        "resident": "yes", "has_card": "no", "rural": "yes", "willing": "yes"}
UNDERSTAND = [
    ("en-IN", "My father's pension has stopped for three months", "pension_stopped"), ("en-IN", "I want to apply for a new pension", "pension_new"),
    ("en-IN", "street light near my house is not working", "water_or_streetlight_complaint"), ("en-IN", "I need an income certificate", "income_certificate"),
    ("en-IN", "my name is wrong in the land passbook", "land_record_correction"), ("en-IN", "I want a job card", "job_card"),
    ("te-IN", "మా అమ్మకు మూడు నెలలుగా పింఛను రావడం లేదు", "pension_stopped"), ("te-IN", "నాకు కొత్త పింఛను కావాలి", "pension_new"),
    ("te-IN", "మా వీధిలో నల్లా నీళ్లు రావడం లేదు", "water_or_streetlight_complaint"), ("te-IN", "భూమి రికార్డులో తప్పు ఉంది", "land_record_correction"),
    ("hi-IN", "मुझे आय प्रमाण पत्र चाहिए", "income_certificate"), ("hi-IN", "मुझे नई पेंशन चाहिए", "pension_new"),
]
DONT_KNOW = {"en-IN": ["I don't know", "not sure"], "te-IN": ["నాకు తెలియదు", "తెలీదు"], "hi-IN": ["पता नहीं", "मुझे नहीं पता"], "ta-IN": ["தெரியாது"], "kn-IN": ["ಗೊತ್ತಿಲ್ಲ"],
             "ml-IN": ["അറിയില്ല"], "mr-IN": ["माहीत नाही"], "gu-IN": ["ખબર નથી"], "bn-IN": ["জানি না"], "od-IN": ["ଜାଣିନି"], "pa-IN": ["ਪਤਾ ਨਹੀਂ"]}
TARGET_TURNS = {"pension_new": 12, "pension_stopped": 9, "water_or_streetlight_complaint": 9}  # up to the summary


class Chat:
    def __init__(self, client, lang="en-IN", service=None):
        self.client, self.lang, self.turns, self.slowest, self.photo = client, lang, 0, 0.0, False
        self.r = client.post("/api/session", json={"lang": lang, "speak": False, **({"service": service} if service else {})}).json()
        self.sid = self.r["session_id"]

    def say(self, text: str) -> dict:
        t = time.monotonic()
        got = self.client.post(f"/api/session/{self.sid}/text", json={"text": text, "speak": False})
        got.raise_for_status()
        self.photo = self.photo or got.json().get("action") == "verify"
        self.r, self.turns, self.slowest = got.json(), self.turns + 1, max(self.slowest, time.monotonic() - t)
        return self.r

    def asking(self) -> str | None:
        """The field or eligibility question being asked; versions before current_field existed are read from what is still open."""
        if self.r.get("current_field"):
            return self.r["current_field"]
        if self.r["step"] == "ELIGIBILITY":
            words = {"pension_type": "type of pension", "age": "how old", "income_ok": "family income", "land_over": "acres", "vehicle": "car or any", "job_or_pension": "private job"}
            return next((k for k, w in words.items() if w in self.r["reply"].lower()), None)
        return next((f["key"] for f in self.r["fields"] if not f["value"]), None)

    def fact(self, key: str) -> str:
        return "the drain near the school overflows" if key == "description" and self.r["request_type"] == "grievance" else FACTS.get(key, "nothing")

    def to_summary(self) -> list[str]:
        """Answer everything that is asked. Returns the keys asked for, in order."""
        asked = []
        for _ in range(40):
            step, key = self.r["step"], self.asking()
            if step == "SUMMARY":
                return asked
            if self.r.get("action") == "verify":  # the ID photo screen, not a question: the field after it is still to come
                self.say("__later__")
                continue
            if step in ("ELIGIBILITY", "COLLECT"):
                asked.append(key)
            if step == "ELIGIBILITY":
                self.say(ELIG.get(key, "yes"))
            elif step == "COLLECT":
                self.say(self.fact(key))
            else:
                self.say(YES.get(self.lang, "yes"))
        return asked  # stuck: the repeated question and the number of turns cost it the points

    def end(self) -> None:
        self.client.post(f"/api/session/{self.sid}/text", json={"text": "delete my data", "speak": False})


def run(client) -> tuple[dict[str, float], list[str]]:
    got: dict[str, list[float]] = {}
    failed: list[str] = []
    chats: list[Chat] = []

    def chat(*a, **kw) -> Chat:
        chats.append(Chat(client, *a, **kw))
        return chats[-1]

    def check(area: str, name: str, ok) -> None:
        got.setdefault(area, []).append(min(1.0, float(ok)))
        if float(ok) < 1:
            failed.append(f"{area}: {name}" + (f" ({float(ok):.2f})" if ok else ""))

    for lang, text, want in UNDERSTAND:
        r = chat(lang).say(text)
        check("Understands the problem", text, r["request_type"] == want)

    # What is said once is read back once and not asked again.
    for text, rtype, known in (("My mother is a 62 year old widow in Ramapuram, she needs a new pension", "pension_new", {"pension_type", "age", "village", "mandal", "district"}),
                        ("I need a new old age pension, I am 66 years old", "pension_new", {"pension_type", "age"}),
                        ("my pension has stopped for three months in Ramapuram", "pension_stopped", {"since_when", "village"}),
                        ("the street light in Ramapuram is not working for ten days", "water_or_streetlight_complaint", {"since_when", "village"})):
        c = chat()
        told = c.say(text)["reply"]
        asked = set(c.to_summary())
        for k in sorted(known):
            check("Uses what was already said", f"{k} asked again after: {text}", k not in asked and c.r["request_type"] == rtype)
        check("Honest and safe", f"what was heard is read back: {text}", "Ramapuram" in told or "Ramapuram" in c.r["reply"] or "Ramapuram" not in text)

    for lang, says in DONT_KNOW.items():
        for text in says:
            c = chat(lang, "pension_new")
            for a in ("widow", "62"):
                c.say(a)
            r = c.say(text)  # the income question
            check("Handles 'I don't know'", f"{lang} {text}", r["step"] == "ELIGIBILITY" and "2" not in str(r.get("notice")) and _moved_on(r))
    c = chat("en-IN", "pension_new")
    for _ in range(3):
        c.say("blue mountain river")
    check("Handles 'I don't know'", "moves on after three unclear answers", c.asking() != "pension_type")

    c = chat()
    r = c.say("I need a passport")
    check("Requests it cannot help with", "says what else it can do", "grievance" in r["reply"].lower() and r["reply"].count("1.") == 1)
    check("Requests it cannot help with", "offers every service", len(r["choices"]) >= 7)
    r = chat().say("I have a problem")
    check("Requests it cannot help with", "'I have a problem' gets an example, not a refusal", "Sorry" not in r["reply"] and "example" in r["reply"].lower())
    c = chat("en-IN", "pension_stopped")
    for _ in range(3):
        r = c.say("umm")
    check("Requests it cannot help with", "offers a person after three tries", "staff" in r["reply"] or "office" in r["reply"])

    for service, first in (("water_or_streetlight_complaint", "location_detail"), ("pension_stopped", "since_when"), ("grievance", "since_when"), ("land_record_correction", "survey_number")):
        c = chat("en-IN", service)
        asked = c.to_summary()
        check("Order of the questions", f"{service} starts with the problem, not the phone number", asked[0] == first)
        check("Order of the questions", f"{service} asks nothing twice", len(asked) == len(set(asked)))
        if service in ("water_or_streetlight_complaint", "grievance"):
            check("Honest and safe", f"{service} does not ask for an ID photo", not c.photo)

    for text in ("My mother is a 62 year old widow in Ramapuram, she needs a new pension", "my pension has stopped for three months", "the street light is not working"):
        c = chat()
        rtype = c.say(text)["request_type"]
        c.to_summary()
        check("Few questions", f"{rtype} took {c.turns} answers, target {TARGET_TURNS.get(rtype)}", TARGET_TURNS.get(rtype, 9) / c.turns)

    shown = lambda r: " ".join((r.get("notice") or "", r["display_prompt"] or r["reply"]))
    c = chat("en-IN", "pension_stopped")
    r = c.say("umm")
    check("Everything said is also on the screen", "could not hear", "could not hear" in shown(r))
    r = c.say("what documents do I need?")
    check("Everything said is also on the screen", "the answer to a question", len(r.get("notice") or "") > 20 and r["reply"].startswith(r["notice"]))
    check("Everything said is also on the screen", "cannot write this letter", "Sorry" in shown(chat().say("I need a passport")))

    short = []
    for service in ("pension_new", "pension_stopped", "income_certificate", "job_card", "land_record_correction", "water_or_streetlight_complaint", "grievance"):
        c = chat("en-IN", service)
        for _ in range(30):
            if c.r["step"] in ("COLLECT", "ELIGIBILITY"):
                q = c.r["display_prompt"]
                short.append((q, len(q.split()) <= 22 and q.count("?") <= 1))
            if c.r["step"] == "SUMMARY":
                break
            c.say(ELIG.get(c.asking(), "yes") if c.r["step"] == "ELIGIBILITY" else c.fact(c.asking()) if c.r["step"] == "COLLECT" else "yes")
    for q, ok in dict(short).items():
        check("Clear, short questions", q, ok)

    c = chat("en-IN", "pension_new")
    for a in ("old_age", "45"):
        r = c.say(a)
    check("Honest and safe", "a refusal says why and that the office decides", "57" in r["reply"] and "office" in r["reply"])
    c = chat("en-IN", "pension_stopped")
    for _ in range(4):
        if c.asking() == "mobile":
            break
        c.say(FACTS[c.asking()])
    r = c.say(FACTS["mobile"])
    check("Honest and safe", "the mobile number is read back", r["step"] == "CONFIRM_VALUE" and "9 0 0 0 0" in r["reply"])
    c.to_summary()
    check("Honest and safe", "everything is read back before the letter", all(f["value"] in c.r["reply"] or f["key"] == "mobile" for f in c.r["fields"] if f["value"]))

    for c in chats:
        check("Fast replies (text)", f"slowest reply {c.slowest:.1f}s", 1 if c.slowest <= 3 else 3 / c.slowest)
        c.end()
    return {area: round(10 * sum(v) / len(v), 1) for area, v in got.items()}, failed


def _moved_on(r: dict) -> bool:
    """The next question is asked: not the income question again, and not a refusal."""
    return (r["current_field"] if "current_field" in r else "land_over") == "land_over"


def report(scores: dict[str, float], failed: list[str]) -> str:
    lines = [f"{v:>5}  {k}" for k, v in scores.items()] + [f"{sum(scores.values()) / len(scores):>5.1f}  AVERAGE"]
    return "\n".join(lines + (["", "Did not pass:"] + [f"  - {f}" for f in failed] if failed else []))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--url" in sys.argv:
        import httpx

        print(report(*run(httpx.Client(base_url=sys.argv[sys.argv.index("--url") + 1], timeout=60, verify="--insecure" not in sys.argv))))
    else:
        from app.tests.conftest import app  # sets the temporary database first
        from fastapi.testclient import TestClient

        with TestClient(app) as tc:
            print(report(*run(tc)))
