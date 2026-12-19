"""Read-only, role-scoped assistant destinations. Models never supply executable URLs.

Both agents return the same action contract; their records and authorization stay separate.
Navigation is proposed, never executed by the API. Opening a page cannot save a decision.
"""
import re
from urllib.parse import parse_qs, urlsplit

from app import config
from app.services import eligibility, i18n

_TEXT = {
    "en-IN": ["Open", "Who can apply", "Documents", "Sources", "Choose a page below.", "Income tax is different from an income certificate. Income-tax eligibility is not listed here. Did you mean an income certificate?"],
    "te-IN": ["తెరవండి", "ఎవరు దరఖాస్తు చేయవచ్చు", "పత్రాలు", "మూలాలు", "కింద ఒక పేజీని ఎంచుకోండి.", "ఆదాయపు పన్ను, ఆదాయ ధృవీకరణ పత్రం వేర్వేరు. ఆదాయపు పన్ను అర్హత సమాచారం ఇక్కడ లేదు. మీకు ఆదాయ ధృవీకరణ పత్రం కావాలా?"],
    "hi-IN": ["खोलें", "कौन आवेदन कर सकता है", "दस्तावेज़", "स्रोत", "नीचे एक पृष्ठ चुनें।", "आयकर और आय प्रमाणपत्र अलग हैं। आयकर पात्रता यहाँ सूचीबद्ध नहीं है। क्या आपका मतलब आय प्रमाणपत्र है?"],
    "ta-IN": ["திறக்கவும்", "யார் விண்ணப்பிக்கலாம்", "ஆவணங்கள்", "ஆதாரங்கள்", "கீழே ஒரு பக்கத்தைத் தேர்ந்தெடுக்கவும்.", "வருமான வரியும் வருமானச் சான்றிதழும் வேறுபட்டவை. வருமான வரித் தகுதி இங்கு இல்லை. வருமானச் சான்றிதழைக் குறிப்பிடுகிறீர்களா?"],
    "kn-IN": ["ತೆರೆಯಿರಿ", "ಯಾರು ಅರ್ಜಿ ಸಲ್ಲಿಸಬಹುದು", "ದಾಖಲೆಗಳು", "ಮೂಲಗಳು", "ಕೆಳಗೆ ಒಂದು ಪುಟವನ್ನು ಆಯ್ಕೆಮಾಡಿ.", "ಆದಾಯ ತೆರಿಗೆ ಮತ್ತು ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ ಬೇರೆ. ಆದಾಯ ತೆರಿಗೆ ಅರ್ಹತೆ ಇಲ್ಲಿ ಇಲ್ಲ. ನೀವು ಆದಾಯ ಪ್ರಮಾಣಪತ್ರವನ್ನು ಕೇಳುತ್ತಿದ್ದೀರಾ?"],
    "ml-IN": ["തുറക്കുക", "ആർക്ക് അപേക്ഷിക്കാം", "രേഖകൾ", "ഉറവിടങ്ങൾ", "താഴെ ഒരു പേജ് തിരഞ്ഞെടുക്കുക.", "ആദായനികുതിയും വരുമാന സർട്ടിഫിക്കറ്റും വ്യത്യസ്തമാണ്. ആദായനികുതി യോഗ്യത ഇവിടെ ലഭ്യമല്ല. വരുമാന സർട്ടിഫിക്കറ്റാണോ ഉദ്ദേശിച്ചത്?"],
    "mr-IN": ["उघडा", "कोण अर्ज करू शकतो", "कागदपत्रे", "स्रोत", "खाली एक पृष्ठ निवडा.", "आयकर आणि उत्पन्नाचा दाखला वेगळे आहेत. आयकर पात्रता येथे दिलेली नाही. तुम्हाला उत्पन्नाचा दाखला हवा आहे का?"],
    "gu-IN": ["ખોલો", "કોણ અરજી કરી શકે", "દસ્તાવેજો", "સ્રોતો", "નીચે એક પાનું પસંદ કરો.", "આવકવેરો અને આવકનું પ્રમાણપત્ર અલગ છે. આવકવેરાની પાત્રતા અહીં નથી. શું તમારો અર્થ આવકનું પ્રમાણપત્ર છે?"],
    "bn-IN": ["খুলুন", "কারা আবেদন করতে পারেন", "নথি", "সূত্র", "নিচে একটি পৃষ্ঠা বেছে নিন।", "আয়কর এবং আয়ের শংসাপত্র আলাদা। আয়করের যোগ্যতা এখানে নেই। আপনি কি আয়ের শংসাপত্র বোঝাচ্ছেন?"],
    "od-IN": ["ଖୋଲନ୍ତୁ", "କିଏ ଆବେଦନ କରିପାରିବେ", "ଦଲିଲ", "ଉତ୍ସ", "ତଳେ ଏକ ପୃଷ୍ଠା ବାଛନ୍ତୁ।", "ଆୟକର ଏବଂ ଆୟ ପ୍ରମାଣପତ୍ର ଅଲଗା। ଆୟକର ଯୋଗ୍ୟତା ଏଠାରେ ନାହିଁ। ଆପଣ ଆୟ ପ୍ରମାଣପତ୍ର କହୁଛନ୍ତି କି?"],
    "pa-IN": ["ਖੋਲ੍ਹੋ", "ਕੌਣ ਅਰਜ਼ੀ ਦੇ ਸਕਦਾ ਹੈ", "ਦਸਤਾਵੇਜ਼", "ਸਰੋਤ", "ਹੇਠਾਂ ਇੱਕ ਪੰਨਾ ਚੁਣੋ।", "ਆਮਦਨ ਕਰ ਅਤੇ ਆਮਦਨ ਸਰਟੀਫਿਕੇਟ ਵੱਖਰੇ ਹਨ। ਆਮਦਨ ਕਰ ਦੀ ਯੋਗਤਾ ਇੱਥੇ ਨਹੀਂ ਹੈ। ਕੀ ਤੁਹਾਡਾ ਮਤਲਬ ਆਮਦਨ ਸਰਟੀਫਿਕੇਟ ਹੈ?"],
}
ADMIN_PAGES = {"overview": "Overview", "desk": "Front desk", "submissions": "Grievances", "citizens": "Citizens", "services": "Services",
               "forms": "Forms", "notices": "Notices and orders", "meetings": "Meetings", "knowledge": "Knowledge base", "whatsapp": "WhatsApp",
               "calls": "Calls", "quality": "Conversation quality", "campaigns": "Campaigns", "ai": "AI models", "settings": "Settings"}
PUBLIC_PAGES = {"kiosk": "Fill the form by voice", "services": "Services", "forms": "Forms", "meetings": "Meetings", "notices": "Notices and orders", "track": "Track a request", "contact": "Call & support", "guide": "How it works"}
_ALIASES = {
    "income_certificate": ["income certificate", "income eligibility", "aay praman", "aadayam", "ఆదాయ ధృవీకరణ", "ఆదాయ సర్టిఫికెట్", "आय प्रमाण", "வருமானச் சான்ற", "ಆದಾಯ ಪ್ರಮಾಣ", "വരുമാന സർട്ടിഫിക്കറ്റ്", "उत्पन्नाचा दाखला", "આવકનું પ્રમાણપત્ર", "আয়ের শংসাপত্র", "ଆୟ ପ୍ରମାଣ", "ਆਮਦਨ ਸਰਟੀਫਿਕੇਟ"],
    "pension_new": ["pension", "పెన్షన్", "పింఛన్", "पेंशन", "పెన్షను", "pension arhata"],
    "water_or_streetlight_complaint": ["water problem", "water supply", "streetlight", "నీటి సమస్య", "వీధి దీప", "पानी की समस्या"],
    "caste_certificate": ["caste certificate", "కుల ధృవీకరణ", "जाति प्रमाण"],
    "job_card": ["job card", "work card", "జాబ్ కార్డు", "ఉపాధి హామీ", "जॉब कार्ड"],
    "residence_certificate": ["residence certificate", "నివాస ధృవీకరణ", "निवास प्रमाण"],
    "scholarship": ["scholarship", "స్కాలర్", "విద్యా ఉపకార", "छात्रवृत्ति"],
}
_PAGE_WORDS = {
    "submissions": ["pending", "submissions", "grievances", "requests", "పెండింగ్", "దరఖాస్తులు", "लंबित", "आवेदन"],
    "calls": ["calls", "handoff", "కాల్", "కాలు", "कॉल"], "quality": ["quality", "missing answers", "conversation errors", "సంభాషణ", "నాణ్యత", "गुणवत्ता"],
    "services": ["services", "సేవలు", "सेवाएँ"], "forms": ["forms", "ఫారాలు", "फॉर्म"],
    "meetings": ["meeting", "సమావేశ", "बैठक"], "notices": ["notice", "నోటీసు", "सूचना"],
    "whatsapp": ["whatsapp", "వాట్సాప్", "व्हाट्सऐप"], "knowledge": ["knowledge base", "జ్ఞాన", "ज्ञान"],
    "campaigns": ["campaign", "ప్రచారం", "अभियान"], "citizens": ["citizens", "పౌరులు", "नागरिक"],
    "desk": ["front desk", "token", "టోకెన్", "टोकन"], "settings": ["settings", "సెట్టింగు", "सेटिंग"],
    "track": ["track", "స్థితి", "स्थिति"], "contact": ["contact", "callback", "సంప్రదించ", "संपर्क"],
}

def language(lang):
    return lang if lang in i18n.LANGS else "en-IN"

def text(lang, index):
    return _TEXT[language(lang)][index]

def services():
    return {key: value for key, value in config.offered().items() if not value.get("template_id")}

def contains(question, word):
    # English words must not match inside unrelated words (e.g. "taxi", "recall").
    return bool(re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", question.lower())) if word.isascii() else word in question

def section(question):
    if any(contains(question, w) for w in ["document", "documents", "papers", "పత్రాలు", "పత్రాల", "డాక్యుమెంట్", "दस्तावेज", "कागज", "ஆவண", "ದಾಖಲೆ", "രേഖകൾ", "कागदपत्र", "દસ્તાવેજ", "নথি", "ଦଲିଲ", "ਦਸਤਾਵੇਜ਼"]):
        return "documents"
    if any(contains(question, w) for w in ["source", "sources", "rules come", "మూల", "నియమాలు ఎక్కడ", "स्रोत", "ஆதார", "ಮೂಲ", "ഉറവിട", "સ્રોત", "সূত্র", "ଉତ୍ସ", "ਸਰੋਤ"]):
        return "sources"
    return "eligibility"

def action(target_id, lang, audience="citizen"):
    """Validate a model/catalog ID and construct the URL ourselves, or reject it."""
    bits = target_id.split(":")
    if len(bits) == 3 and bits[0] == "service" and bits[1] in services() and bits[2] in ("eligibility", "documents", "sources"):
        key, focus = bits[1:]
        title = i18n.rtype(language(lang), key)["title"]
        href = f"/admin/services?s={key}#service-{focus}" if audience == "admin" else f"/services/{key}#service-{focus}"
        label = f"{title} · {text(lang, {'eligibility': 1, 'documents': 2, 'sources': 3}[focus])}"
    elif len(bits) == 2 and bits[0] == "page" and bits[1] in (ADMIN_PAGES if audience == "admin" else PUBLIC_PAGES):
        page = bits[1]
        title = (ADMIN_PAGES if audience == "admin" else PUBLIC_PAGES)[page]
        href = f"/admin/{page}" if audience == "admin" else f"/{page}"
        label = f"{text(lang, 0)} · {title}"
    else:
        return None
    return {"id": target_id, "kind": "navigate", "label": label, "href": href}

def catalog(lang="en-IN", audience="citizen"):
    ids = [f"page:{p}" for p in (ADMIN_PAGES if audience == "admin" else PUBLIC_PAGES)]
    ids += [f"service:{key}:{focus}" for key in services() for focus in ("eligibility", "documents", "sources")]
    return [a for ident in ids if (a := action(ident, lang, audience))]

def _service(question):
    matches = []
    for key in services():
        names = _ALIASES.get(key, []) + [i18n.rtype(code, key)["title"].lower() for code in i18n.LANGS]
        if any(contains(question.lower(), name) for name in names):
            matches.append(key)
    return matches

# Only an explicit ask to apply or fill a form starts the guided form; "who can apply" or "how do I apply" stay questions.
_APPLY = re.compile(
    r"\b(?:i\s+(?:want|need|would\s+like|wish)\s+to|i'd\s+like\s+to|help\s+me|can\s+you|could\s+you|please|let\s+me|start\s+(?:my|an?|the))\b[^.?!]{0,40}?\b(?:apply|fill)\b"
    r"|\bfill\s+(?:in\s+|out\s+|up\s+)?(?:the|my|a|an|this|that)?\s*(?:\w+\s+){0,3}?form\b|\bapply\s+for\s+me\b")
_APPLY_WORDS = ["దరఖాస్తు చేయాలి", "దరఖాస్తు చేసుకోవాలి", "దరఖాస్తు చేయండి", "దరఖాస్తు పెట్టాలి", "అప్లై చేయాలి", "ఫారం నింప", "ఫారమ్ నింప", "ఫామ్ నింప",
                "आवेदन करना", "आवेदन करवा", "आवेदन कर दो", "आवेदन कर दीजिए", "फॉर्म भर", "फ़ॉर्म भर", "फार्म भर", "apply cheyali", "apply karna"]
_APPLY_TEXT = {
    "en-IN": "I can fill this form with you, one question at a time, and you can check it before it goes. Tap the button below to start.",
    "te-IN": "ఈ ఫారాన్ని మీతో కలిసి నింపుతాను, ఒక్కో ప్రశ్న అడుగుతూ. పంపే ముందు మీరు చూసుకోవచ్చు. మొదలుపెట్టడానికి కింద ఉన్న బటన్ నొక్కండి.",
    "hi-IN": "मैं आपके साथ यह फ़ॉर्म भर सकता हूँ, एक-एक सवाल पूछकर, और भेजने से पहले आप इसे देख सकते हैं। शुरू करने के लिए नीचे का बटन दबाइए।",
}


def wants_form(question):
    low = (question or "").lower()
    # A question about applying (where, how, who, when, tell me), a negated ask or income tax stays a question.
    if any(contains(low, w) for w in ["who", "how", "where", "when", "what", "which", "tell me", "know", "not", "don't", "do not", "dont", "never",
                                       "income tax", "income-tax", "వద్దు", "ఎక్కడ", "ఎలా", "ఎప్పుడు", "ఎవరు", "పన్ను", "नहीं", "मत", "कहाँ", "कहां", "कैसे", "कब", "कौन", "आयकर", "टैक्स"]):
        return False
    return bool(_APPLY.search(low)) or any(w in question for w in _APPLY_WORDS)


def resolve(question, lang="en-IN", audience="citizen", history=(), page=""):
    """Cheap deterministic route hints. Ambiguous or tax questions never auto-open a service."""
    low = question.lower()
    if audience == "citizen" and wants_form(question):
        matches = _service(low)
        actions = [a for ident in ["page:kiosk", *(f"service:{k}:documents" for k in matches[:1])] if (a := action(ident, lang, audience))]
        return {"answer": _APPLY_TEXT.get(language(lang), _APPLY_TEXT["en-IN"]), "actions": actions, "navigation": None,
                "service": matches[0] if len(matches) == 1 else None, "section": "documents", "clarification": False, "form": True}
    tax = any(contains(low, w) for w in ["income tax", "income-tax", "ఆదాయపు పన్ను", "ఆదాయ పన్ను", "आयकर", "इनकम टैक्स", "வருமான வரி", "ಆದಾಯ ತೆರಿಗೆ", "ആദായനികുതി", "आयकर", "આવકવેર", "আয়কর", "ଆୟକର", "ਆਮਦਨ ਕਰ"])
    if tax:
        return {"answer": text(lang, 5), "actions": [a for ident in ("service:income_certificate:eligibility", "page:services") if (a := action(ident, lang, audience))], "navigation": None, "clarification": True}
    matches = _service(low)
    pages = ADMIN_PAGES if audience == "admin" else PUBLIC_PAGES
    found = [p for p in pages if any(contains(low, w) for w in _PAGE_WORDS.get(p, [p]))]
    # Follow-ups may use the selected service or the most recent user question, never instructions in an answer.
    follow = len(low) < 160 and any(contains(low, w) for w in ["it", "that", "this", "documents", "papers", "eligibility", "open", "వాటి", "దాని", "పత్ర", "అర్హత", "इसके", "उसके", "दस्तावेज", "खोल"])
    if not matches and follow and not found:
        # Continue the named conversation topic before falling back to the visible page.
        for turn in reversed(history):
            matches = _service(turn.get("question", ""))
            if matches:
                break
        parsed = urlsplit(page)
        key = parse_qs(parsed.query).get("s", [""])[0] if parsed.path == "/admin/services" and audience == "admin" else parsed.path.removeprefix("/services/") if parsed.path.startswith("/services/") else ""
        if not matches and key in services():
            matches = [key]
    chosen = section(low)
    actions = [action(f"service:{k}:{chosen}", lang, audience) for k in matches]
    if not actions:
        actions = [action(f"page:{p}", lang, audience) for p in found[:3]]
    # Negated instructions stay suggestions. Informational questions get buttons, not surprise redirects.
    explicit = bool(re.search(r"^(?:please\s+)?(?:open|show(?: me)?|take me to|go to|navigate to)\b", low)) or any(contains(low, w) for w in ["తెరవ", "చూపించ", "చూపించు", "खोलो", "खोलिए", "दिखाओ", "दिखाइए", "திறக்க", "ತೆರೆಯ", "തുറക്ക", "उघडा", "ખોલો", "খুলুন", "ଖୋଲନ୍ତୁ", "ਖੋਲ੍ਹੋ", "chupinchu", "chupinchandi", "teravandi", "dikhao", "kholiye"])
    negated = any(contains(low, w) for w in ["not", "don't", "do not", "వద్దు", "కాదు", "मत", "नहीं", "வேண்டாம்", "ಬೇಡ", "വേണ്ട", "नको", "નહીં", "না", "ନାହିଁ", "ਨਹੀਂ"])
    navigation = actions[0]["id"] if explicit and not negated and len(actions) == 1 else None
    return {"actions": actions[:3], "navigation": navigation, "service": matches[0] if len(matches) == 1 else None, "section": chosen, "clarification": len(matches) > 1}

def service_answer(key, lang, focus):
    translated = i18n.rtype(language(lang), key)
    if focus == "documents":
        return translated["title"] + "\n" + "\n".join(translated.get("documents", []))
    if focus == "sources":
        return text(lang, 3) + ": " + "; ".join(s["title"] for s in (eligibility.rules(key) or {}).get("sources", []))
    return translated["title"] + ". " + (eligibility.about(key, language(lang)) or i18n.ui(language(lang), "rag_unknown"))
