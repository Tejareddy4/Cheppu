"""What the phone agent looks up when it does not know: services, forms, notices and orders, meetings, then the knowledge base,
and a caller's own application or grievance status. Everything here is plain Python over the store, so it answers without
any AI model; only the last step (knowledge base) may call one, and the caller of this module puts a time limit on it."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone

from app import config
from app.graph.classifier import classify_rules
from app.services import eligibility, form_agent, i18n, quality, rag, store

log = logging.getLogger("cheppu.phone_lookup")
KB_HEADROOM = 2.0  # seconds left for the words-only answer and the network after a slow knowledge base answer
REF_SCAN = 1000  # recent submissions searched for a CH- reference when no caller number came with the call

# Words that say which kind of thing the caller is asking about (English, Telugu, Hindi; the agent may also pass English).
_KIND_WORDS = {
    "meeting": ["meeting", "meetings", "sabha", "gram sabha", "సమావేశ", "మీటింగ్", "సభ", "बैठक", "मीटिंग", "सभा"],
    "order": ["order", "orders", "g.o", "go ", "government order", "ఉత్తర్వు", "జీవో", "आदेश", "जीओ"],
    "notice": ["notice", "notices", "notification", "note", "notes", "news", "announcement", "నోటీసు", "ప్రకటన", "సమాచారం",
               "सूचना", "नोटिस", "अधिसूचना"],
    "form": ["form", "forms", "application form", "ఫారం", "ఫారమ్", "దరఖాస్తు", "फॉर्म", "फार्म", "आवेदन"],
    "status": ["status", "track", "where is my", "my application", "my request", "my complaint", "my grievance", "reference",
               "స్థితి", "స్టేటస్", "నా దరఖాస్తు", "నా ఫిర్యాదు", "स्थिति", "स्टेटस", "मेरा आवेदन", "मेरी शिकायत"],
}

_SAY = {
    "none": {"te-IN": "ఆ వివరం ఇప్పుడు నా దగ్గర లేదు. కార్యాలయం వారు నిర్ధారిస్తారు.",
             "hi-IN": "यह जानकारी अभी मेरे पास नहीं है। कार्यालय पुष्टि करेगा।",
             "en-IN": "I do not have that detail right now. The office will confirm it."},
    "no_meeting": {"te-IN": "ప్రస్తుతం రాబోయే సమావేశాలు ఏవీ నమోదు కాలేదు.", "hi-IN": "अभी कोई आने वाली बैठक दर्ज नहीं है।",
                   "en-IN": "No upcoming meetings are listed right now."},
    "meeting": {"te-IN": "రాబోయే సమావేశం: {name}, {date} న {time}.", "hi-IN": "अगली बैठक: {name}, {date} को {time}।",
                "en-IN": "Next meeting: {name}, on {date} at {time}."},
    "agenda": {"te-IN": "{name}, {date} న {time}. చర్చించే విషయాలు: {items}.", "hi-IN": "{name}, {date} को {time}। चर्चा के विषय: {items}।",
               "en-IN": "{name}, on {date} at {time}. The agenda is: {items}."},
    "forms": {"te-IN": "ఈ ఫారాలు అందుబాటులో ఉన్నాయి: {names}.", "hi-IN": "ये फॉर्म उपलब्ध हैं: {names}।",
              "en-IN": "These forms are available: {names}."},
    "sample": {"te-IN": "ఇవి నమూనా వివరాలు. వెళ్లే ముందు కార్యాలయంలో నిర్ధారించుకోండి.",
               "hi-IN": "ये नमूना विवरण हैं। जाने से पहले कार्यालय से पुष्टि करें।",
               "en-IN": "These are sample details. Confirm with the office before visiting."},
    "status": {"te-IN": "మీ దరఖాస్తు {title}, నంబరు {ref}, {day} నాడు పంపారు. ప్రస్తుత స్థితి: {status}.{note}",
               "hi-IN": "आपका आवेदन {title}, नंबर {ref}, {day} को भेजा गया। अभी की स्थिति: {status}.{note}",
               "en-IN": "Your request {title}, reference {ref}, sent on {day}. Current status: {status}.{note}"},
    "undecided": {"te-IN": " ఇంకా నిర్ణయం నమోదు కాలేదు.", "hi-IN": " अभी तक कोई फ़ैसला दर्ज नहीं हुआ है।", "en-IN": " No decision is recorded yet."},
    "status_office": {"te-IN": " వివరాలకు సంప్రదించండి: {office}.", "hi-IN": " जानकारी के लिए संपर्क करें: {office}।", "en-IN": " For details, contact: {office}."},
    "your_ref": {"te-IN": "మీ రిఫరెన్స్ నంబరు {ref}. మళ్ళీ {ref}. దరఖాస్తు స్థితి తెలుసుకోవడానికి ఈ నంబరు చెప్పండి.",
                 "hi-IN": "आपका रेफ़रेंस नंबर है {ref}. फिर से, {ref}. स्थिति जानने के लिए यह नंबर बताइए।",
                 "en-IN": "Your reference number is {ref}. Once more, {ref}. Say this number to check the status later."},
    "acknowledged": {"te-IN": " కార్యాలయం దీన్ని నంబరు {office_ref} తో నమోదు చేసింది.",
                     "hi-IN": " कार्यालय ने इसे नंबर {office_ref} से दर्ज किया है।",
                     "en-IN": " The office has acknowledged it with number {office_ref}."},
    "which_service": {"te-IN": "మీకు {n} దరఖాస్తులు ఉన్నాయి: {items}. దేని స్థితి కావాలి?", "hi-IN": "आपके {n} आवेदन हैं: {items}। किसकी स्थिति चाहिए?",
                      "en-IN": "You have {n} applications: {items}. Which one do you want to know about?"},
    "which_date": {"te-IN": "{title} కోసం మీకు {n} దరఖాస్తులు ఉన్నాయి, కొత్తది ముందు: {items}. ఏది కావాలి?",
                   "hi-IN": "{title} के आपके {n} आवेदन हैं, नया पहले: {items}। कौन सा चाहिए?",
                   "en-IN": "You have {n} applications for {title}, newest first: {items}. Which one?"},
    # the number is missing or not proven, so nothing was looked up: a general line, never the reason
    "need_ref": {"te-IN": "మీ దరఖాస్తు స్థితి ఇప్పుడు నేరుగా చూడలేకపోతున్నాను. మీ సీ హెచ్ రిఫరెన్స్ నంబరు చెప్తారా?",
                 "hi-IN": "अभी आपके आवेदन की स्थिति सीधे नहीं देख पा रही। क्या आप अपना सी एच रेफरेंस नंबर बताएंगे?",
                 "en-IN": "I cannot check your status directly right now. Can you tell me your C H reference number?"},
    "no_status": {"te-IN": "ఈ నంబరుతో దరఖాస్తు ఏదీ దొరకలేదు. మీ సీ హెచ్ రిఫరెన్స్ నంబరు చెప్తారా?",
                  "hi-IN": "इस नंबर पर कोई आवेदन नहीं मिला। क्या आप अपना सी एच रेफरेंस नंबर बताएंगे?",
                  "en-IN": "I could not find a request on this number. Can you tell me your C H reference number?"},
}
_STATUS_WORDS = {
    "received": {"te-IN": "అందింది", "hi-IN": "प्राप्त हुआ", "en-IN": "received"},
    "in_progress": {"te-IN": "పరిశీలనలో ఉంది", "hi-IN": "जांच में है", "en-IN": "being processed"},
    "approved": {"te-IN": "ఆమోదించబడింది", "hi-IN": "स्वीकृत", "en-IN": "approved"},
    "rejected": {"te-IN": "తిరస్కరించబడింది", "hi-IN": "अस्वीकृत", "en-IN": "rejected"},
    "closed": {"te-IN": "ముగిసింది", "hi-IN": "बंद हो गया", "en-IN": "closed"},
}


def say(key: str, lang: str, **kw) -> str:
    return (_SAY[key].get(lang) or _SAY[key]["en-IN"]).format(**kw)


_STOP = {"the", "and", "for", "who", "what", "when", "where", "which", "how", "why", "are", "was", "were", "this", "that", "there",
         "any", "about", "with", "from", "have", "has", "had", "you", "your", "can", "will", "please", "tell", "know", "want", "need",
         "yesterday", "today", "now", "get", "give", "all", "our", "they", "them", "their", "not", "does", "did", "office", "government"}


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^\w\u0900-\u0DFF]+", text.lower()) if len(w) >= 3 and w not in _STOP}


# "I applied, what happened to it?" asks for a status without using the word.
_FILED = ("application", "request", "complaint", "అప్లికేషన్", "దరఖాస్తు", "ఫిర్యాదు", "కంప్లైంట్", "आवेदन", "एप्लीकेशन", "शिकायत")
_WHAT_HAPPENED = ("what happened", "ఏమైంది", "ఏమయింది", "ఏమయ్యింది", "क्या हुआ")


def kinds(text: str) -> set[str]:
    low = f" {text.lower()} "
    found = {k for k, ws in _KIND_WORDS.items() if any(w in low for w in ws)}
    if any(w in low for w in _FILED) and any(w in low for w in _WHAT_HAPPENED):
        found.add("status")
    return found


def _score(q: set[str], *texts: str) -> int:
    return len(q & _words(" ".join(t for t in texts if t)))


def _plain(x: str) -> str:
    return re.sub(r"\s*\(SAMPLE[^)]*\)", "", x or "")


def _first(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?।])\s+", (text or "").strip())
    return " ".join(parts[:n])


_MONTHS = {"te-IN": ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జూలై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్", "నవంబర్", "డిసెంబర్"],
           "hi-IN": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
           "en-IN": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]}


def spoken_date(date: str, lang: str) -> str:
    """'2026-12-13' as '13 December': text-to-speech reads an ISO date digit by digit."""
    m = re.fullmatch(r"\s*\d{4}-(\d{2})-(\d{2})\s*", str(date or ""))
    if not m or not 1 <= int(m.group(1)) <= 12:
        return str(date)
    return f"{int(m.group(2))} {_MONTHS.get(lang, _MONTHS['en-IN'])[int(m.group(1)) - 1]}"


def spoken_time(clock: str, lang: str) -> str:
    """'12:00' as 'మధ్యాహ్నం 12 గంటలకు' / 'दोपहर 12 बजे' / '12 PM'. Text-to-speech turned '12:00 కు' into 'గంటలకు గంటలకు'."""
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(clock or ""))
    if not m:
        return str(clock)
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return str(clock)
    h12 = h % 12 or 12
    if lang == "te-IN":
        part = "ఉదయం" if h < 12 else "మధ్యాహ్నం" if h < 16 else "సాయంత్రం" if h < 20 else "రాత్రి"
        return f"{part} {h12} గంటలకు" if not mi else f"{part} {h12} గంటల {mi} నిమిషాలకు"
    if lang == "hi-IN":
        part = "सुबह" if h < 12 else "दोपहर" if h < 16 else "शाम" if h < 20 else "रात"
        return f"{part} {h12} बजे" if not mi else f"{part} {h12} बजकर {mi} मिनट पर"
    return f"{h12}{f':{mi:02d}' if mi else ''} {'AM' if h < 12 else 'PM'}"


def meetings(lang: str) -> str:
    now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M")
    up = sorted((m for m in store.list_meetings() if f"{m['date']} {m['time']}" >= now), key=lambda m: f"{m['date']} {m['time']}")
    if not up:
        return say("no_meeting", lang)
    m = up[0]
    return say("meeting", lang, name=m["name"], date=spoken_date(m["date"], lang), time=spoken_time(m["time"], lang)) + (f" {_first(m['description'], 1)}" if m["description"] else "")


_WHO_CAN = re.compile(r"\bwho (?:can|could|may|all can) (?:apply|get)\b|ఎవరు (?:అప్లై|దరఖాస్తు)|ఎవరికి (?:వస్తుంది|ఇస్తారు)|कौन (?:अप्लाई|आवेदन)|किसे मिल|किसको मिल")
_AGENDA = ("agenda", "discuss", "అజెండా", "ఎజెండా", "చర్చ", "एजेंडा", "चर्चा")


def agenda(question: str, lang: str) -> str:
    """What the meeting they mean will discuss; the item they name, in full. "" when no upcoming meeting has an agenda."""
    from app.services import meetings as village

    m = village.find(question) or next(iter(village.split()[0]), None)
    items = [a for a in (m or {}).get("agenda", []) if a.get("name") or a.get("description")]
    if not items:
        return ""
    q = _words(question)
    named = [a for a in items if a.get("description") and q & _words(a.get("name") or "")]
    if len(named) == 1:
        return f"{named[0]['name']}: {_first(named[0]['description'], 3)}"
    return say("agenda", lang, name=m["name"], date=spoken_date(m["date"], lang), time=spoken_time(m["time"], lang), items=", ".join(a.get("name") or a["description"] for a in items))


def _notice_text(n: dict, lang: str) -> str:
    te = lang == "te-IN" and n.get("title_te")
    return f"{n.get('title_te') if te else n['title']}. {_first(n.get('body_te') if te and n.get('body_te') else n['body'])}"


def search(question: str, lang: str, kb: bool = True) -> dict:
    """The best plain answer to a free question, or state NOT_FOUND. Never raises for missing data.
    kb=False: only the services, meetings, notices and forms records, without the knowledge base."""
    q, ks = _words(question), kinds(question)
    if "status" in ks and "meeting" not in ks:  # "what is the status of tomorrow's meeting" is about the meeting
        return {"state": "NEED_STATUS", "source": "status", "speech": ""}
    low = question.lower()
    service = next(iter(classify_rules(question).types), None)
    if service and (_WHO_CAN.search(low) or any(w in low for w in ("eligib", "అర్హ", "ఎలిజిబిలిటీ", "पात्र", "एलिजिबिलिटी"))):
        if service == "pension_stopped" and "pension_new" in config.REQUEST_TYPES:
            service = "pension_new"  # "pension" alone means the stopped-pension letter, which has no rules on who can get one
        rules = eligibility.about(eligibility.service_of(service), lang) if eligibility.service_of(service) in config.REQUEST_TYPES else ""
        if rules:
            return {"state": "ANSWERED", "source": "services", "service": service, "speech": f"{i18n.rtype(lang, service)['title']}. {rules}"}
    if any(w in low for w in _AGENDA) and (said := agenda(question, lang)):
        return {"state": "ANSWERED", "source": "meetings", "speech": said}
    # Specific questions need the actual record, not a generic checklist or the next meeting's date.
    detail = bool(re.search(r"\b(?:fees?|cost|deadline|eligible|eligibility|agenda|venue|yesterday|last|previous|why|cancel\w*|reschedul\w*)\b", low)) or any(word in low for word in (
        "రుసుము", "ఖర్చు", "గడువు", "అర్హ", "ఎలిజిబిలిటీ", "వయసు", "అజెండా", "నిన్న", "గత ", "రద్దు",
        "शुल्क", "लागत", "अंतिम तिथि", "पात्र", "एलिजिबिलिटी", "उम्र", "एजेंडा", "पिछली", "रद्द",
    )) or (service != "income_certificate" and any(word in low for word in ("ఆదాయం", "आय ")))  # there, income is the service's name
    documents = any(word in low for word in ("document", "paper", "checklist", "పత్ర", "కాగిత", "दस्तावेज", "कागज"))
    apply = any(word in low for word in ("where", "apply", "ఎక్కడ", "అప్లై", "कहाँ", "कहां", "अप्लाई"))
    schedule = any(word in low for word in ("when", "next", "upcoming", "time", "tomorrow", "status", "రేపు", "స్టేటస్", "స్థితి", "स्टेटस", "ఎప్పుడు", "సమయం", "తదుపరి", "कब", "अगली", "समय"))
    if "meeting" in ks and schedule and not detail and not any(word in low for word in ("where", "who", "ఎక్కడ", "ఎవరు", "कहाँ", "कौन")):
        return {"state": "ANSWERED", "source": "meetings", "speech": meetings(lang)}
    if service and service in config.REQUEST_TYPES and (documents or apply) and not detail and not ks & {"order", "notice"}:
        t = i18n.rtype(lang, service)
        docs = [_plain(d) for d in t["documents"]][:4]
        warning = " " + say("sample", lang) if any("SAMPLE" in x for x in [t["office"], *t["documents"]]) else ""
        return {"state": "ANSWERED", "source": "services", "service": service,
                "speech": ". ".join([t["title"], _plain(t["office"]), *docs]) + "." + warning}
    notices = store.list_notices()
    if "order" in ks:
        notices = [n for n in notices if n.get("kind") == "order"] or notices
    best = max(notices, key=lambda n: _score(q, n["title"], n.get("title_te", ""), n["body"], n.get("body_te", "")), default=None)
    if best and not detail and _score(q, best["title"], best.get("title_te", ""), best["body"], best.get("body_te", "")) >= 2:
        return {"state": "ANSWERED", "source": "notices", "speech": _notice_text(best, lang)}
    forms = form_agent.list_forms()
    hit = max(forms, key=lambda f: _score(q, f["title"], f["office"], " ".join(f["keywords"])), default=None)
    if hit and documents and not detail and _score(q, hit["title"], hit["office"], " ".join(hit["keywords"])) >= 2:
        docs = [_plain(d) for d in hit["documents"]][:3]
        return {"state": "ANSWERED", "source": "forms", "speech": ". ".join([hit["title"], hit["office"], *docs]) + "."}
    if "form" in ks and forms and not detail and not (q - {"form", "forms", "available", "list"}):
        return {"state": "ANSWERED", "source": "forms", "speech": say("forms", lang, names=", ".join(f["title"] for f in forms[:5]))}
    ans = kb_answer(question, lang) if kb else ""
    if ans and ans != i18n.ui(lang, "rag_unknown"):
        return {"state": "ANSWERED", "source": "knowledge_base", "speech": ans}
    return {"state": "NOT_FOUND", "source": "", "speech": say("none", lang)}


def answer(question: str, lang: str, channel: str, *, history: str = "") -> str:
    """A free question on the website or the kiosk: the knowledge base answer first, as before. When it does not know
    (no AI key, credits run out, the search failed), the services, meetings, notices and forms records answer instead,
    so a question the records cover is never met with "I do not know". (Not the loose words-only record match the
    phone uses: mid-form, "where do I submit this?" would get some other service's record.)"""
    unknown = i18n.ui(lang, "rag_unknown")
    with quality.capture(question, lang, channel, history=history) as trace:
        try:
            ans = rag.answer(question, lang, channel, record=False, **({"history": history} if history else {}))
        except Exception as e:
            log.warning("%s answer failed: %s", channel, e)
            quality.mark(outcome="error")
            ans = ""
        if not ans or ans == unknown:
            try:
                r = search(question, lang, kb=False)
                ans = r["speech"] if r["state"] == "ANSWERED" else unknown
                if ans != unknown:
                    quality.mark(outcome="unverified", answer_origin="records", sources=[*trace["sources"],
                        {"source": r.get("source", "records"), "text": ans, "used": True, "score": 1, "by": "record"}])
                elif trace["outcome"] != "error":
                    quality.mark(outcome="missing")
            except Exception as e:
                log.warning("%s records answer failed: %s", channel, e)
                quality.mark(outcome="error")
                ans = unknown
        quality.mark(answer=ans)
        if quality.enabled():
            try:  # log the final outcome once, after the records fallback
                store.log_question(channel, lang, question, ans != unknown)
            except Exception as e:
                log.warning("question log failed: %s", e)
    return ans


_kb_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="phone-kb")


def kb_answer(question: str, lang: str) -> str:
    """The knowledge base answer within the phone tool's time limit. The model (and the embedding call before it) can be slow;
    rather than let the whole tool time out into a generic "sorry", a slow answer is replaced by the best matching record,
    found by words alone, which the agent says in the caller's language. None found: the "I do not know" line as before."""
    budget = max(1.0, config.PHONE_TOOL_TIMEOUT - KB_HEADROOM)
    def generate():
        # A timed-out worker's later answer was never heard and must not become a recorded citizen answer.
        with quality.evaluation(), quality.capture(question, lang, "phone") as evidence:
            answer = rag.answer(question, lang, "phone")
        return answer, evidence

    with quality.capture(question, lang, "phone", surface="phone_lookup", input_mode="voice"):
        job = _kb_pool.submit(generate)
        try:
            answer, evidence = job.result(timeout=budget)
            quality.mark(**{k: v for k, v in evidence.items() if k in ("sources", "models", "outcome", "retrieval_ms", "generation_ms", "embedding_cached")})
        except FutureTimeout:
            log.warning("phone lookup: knowledge base answer took over %ss, answering from the best record", budget)
            answer = rag.quick_answer(question)
            quality.mark(outcome="fallback")
        except Exception as e:
            log.warning("phone lookup: knowledge base answer failed: %s", e)
            answer = rag.quick_answer(question)
            quality.mark(outcome="fallback")
        quality.mark(answer=answer)
        if quality.enabled():
            try:
                store.log_question("phone", lang, quality.clean(question), bool(answer) and answer != i18n.ui(lang, "rag_unknown"))
            except Exception as exc:
                log.warning("Question record not saved: %s", type(exc).__name__)
    return answer


def _title(rtype: str, lang: str) -> str:
    try:
        return i18n.rtype(lang, rtype)["title"]
    except KeyError:
        return config.REQUEST_TYPES.get(rtype, {}).get("title_en", rtype)


def _day(sub: dict, lang: str) -> str:
    """The day it was sent, in India, as it is said aloud."""
    at = datetime.fromisoformat(sub["created_at"])
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)  # SQLite keeps UTC without saying so
    return spoken_date(at.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d"), lang)


def _office(sub: dict, lang: str) -> str:
    """The office it went to, in the caller's language when it is the service's usual office."""
    try:
        usual = sub["office"] == i18n.rtype(sub["lang"], sub["request_type"])["office"]
        return _plain(i18n.rtype(lang, sub["request_type"])["office"] if usual else sub["office"])
    except KeyError:
        return _plain(sub["office"])


def _choose(subs: list[dict], service: str, number: int, lang: str) -> dict | str:
    """The one application meant, or the question to ask: first which service, then which date. subs: newest first."""
    if len(subs) < 2:
        return subs[0]
    kinds_ = list(dict.fromkeys(s["request_type"] for s in subs))
    if len(kinds_) > 1:
        want = [service] if service in kinds_ else [k for k in classify_rules(service).types if k in kinds_] if service else []
        if service and not want:  # an official form is known by its title only
            scores = {k: _score(_words(service), _title(k, lang), _title(k, "en-IN")) for k in kinds_}
            best = max(scores.values())
            want = [k for k in kinds_ if best and scores[k] == best]
        if len(want) != 1:
            count = {k: sum(s["request_type"] == k for s in subs) for k in kinds_}
            return say("which_service", lang, n=len(subs), items=", ".join(f"{count[k]} {_title(k, lang)}" for k in kinds_))
        subs = [s for s in subs if s["request_type"] == want[0]]
    if len(subs) > 1 and not 1 <= number <= len(subs):
        return say("which_date", lang, n=len(subs), title=_title(subs[0]["request_type"], lang),
                   items=", ".join(f"{i}. {_day(s, lang)}" for i, s in enumerate(subs[:4], 1)))
    return subs[number - 1] if len(subs) > 1 else subs[0]


def status(mobile: str, ref: str, lang: str, service: str = "", number: int = 0) -> dict:
    """A caller's application or grievance status, by the number they call from and/or the CH- reference they say.
    With several applications it asks which one: service, then number (1 = the newest of that service)."""
    ref = re.sub(r"[^A-Z0-9]", "", (ref or "").upper())
    ref = f"CH-{ref[2:]}" if ref.startswith("CH") and len(ref) > 2 else (f"CH-{ref}" if len(ref) == 6 else "")
    subs = store.list_submissions(mobile, limit=20) if mobile else []
    hit = next((s for s in subs if s["ref"] == ref), None) if ref else (_choose(subs, service, number, lang) if subs else None)
    if isinstance(hit, str):
        return {"state": "CHOOSE", "speech": hit, "found": False}
    if not hit and ref and not mobile:
        # No caller number reached us (the phone platform did not pass it): the CH- reference alone works like a tracking
        # number. The tool still needs the agent token, and the reply never reads out personal details.
        hit = next((s for s in store.list_submissions(None, limit=REF_SCAN) if s["ref"] == ref), None)
    if not hit:
        return {"state": "NOT_FOUND", "speech": say("no_status" if mobile or ref else "need_ref", lang), "found": False}
    title = _title(hit["request_type"], lang)
    st = hit["status"] or "received"
    word = (_STATUS_WORDS.get(st) or {}).get(lang) or (_STATUS_WORDS.get(st) or {}).get("en-IN") or st.replace("_", " ")
    note = f" {hit['status_note']}." if hit.get("status_note") else ""
    if st == "rejected" and hit.get("missing_docs"):
        note += " " + ", ".join(hit["missing_docs"]) + "."
    if office_ref := (hit.get("office_ref") or "").strip():  # the office's own number, only once the office gave one
        note += say("acknowledged", lang, office_ref=" ".join(re.sub(r"[^A-Za-z0-9]", "", office_ref)))
    if st in ("received", "in_progress"):  # no number of days: the office has not given one
        note += say("undecided", lang)
    office = _office(hit, lang)
    if office:
        note += say("status_office", lang, office=office.rstrip(" .।"))
    spoken_ref = " ".join(hit["ref"].replace("-", ""))  # one character at a time
    return {"state": "ANSWERED", "speech": say("status", lang, title=title, ref=spoken_ref, day=_day(hit, lang), status=word, note=note), "found": True,
            "ref": hit["ref"], "status": st, "title": title, "office": office}
