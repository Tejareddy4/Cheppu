"""Immediate danger first: a live wire, a gas leak, a fire, a wall that fell. Before any form, the citizen is told to call 112,
the national emergency number, and the request is marked urgent for the office. Words only (no model), so it works when
the AI is down and never delays the reply. Kept to strong phrases: a missed phrase only means the usual flow."""
import re

EMERGENCY = "112"
_PHRASES = [
    # English
    "live wire", "wire fell", "wire has fallen", "wire is hanging", "electric shock", "current shock", "electrocut", "gas leak",
    "cylinder leak", "on fire", "fire broke", "house fire", "caught fire", "building collapse", "wall collapse", "wall fell",
    "roof fell", "roof collapse", "drowning", "snake bite", "unconscious", "bleeding",
    # Telugu
    "కరెంట్ తీగ", "కరెంటు తీగ", "విద్యుత్ తీగ", "తీగ తెగి", "తీగ పడి", "కరెంట్ షాక్", "షాక్ కొట్టి", "గ్యాస్ లీక్", "మంటలు",
    "అగ్ని ప్రమాదం", "నిప్పు అంటుకు", "గోడ కూలి", "ఇల్లు కూలి", "పైకప్పు కూలి", "కూలిపోయింది", "మునిగిపోతు", "పాము కాటు", "పాము కరిచి",
    "స్పృహ తప్పి", "రక్తం కారు",
    # Hindi
    "बिजली का तार", "तार गिर", "करंट लग", "गैस लीक", "आग लग", "दीवार गिर", "छत गिर", "इमारत गिर", "डूब रहा", "डूब रही",
    "सांप ने काट", "साँप ने काट", "बेहोश", "खून बह",
    # Kannada
    "ವಿದ್ಯುತ್ ತಂತಿ", "ಕರೆಂಟ್ ತಂತಿ", "ಕರೆಂಟ್ ಶಾಕ್", "ಗ್ಯಾಸ್ ಸೋರಿಕೆ", "ಬೆಂಕಿ", "ಗೋಡೆ ಕುಸಿ", "ಹಾವು ಕಚ್ಚಿ", "ಪ್ರಜ್ಞೆ ತಪ್ಪಿ",
]
_RE = re.compile("|".join(re.escape(p) for p in sorted(_PHRASES, key=len, reverse=True)), re.IGNORECASE)
_LINE = {
    "en-IN": "If anyone is in danger right now, please call 112 first. That is the emergency number. Stay away from the danger. "
             "Your complaint will be marked urgent for the office.",
    "te-IN": "ఇప్పుడు ఎవరికైనా ప్రమాదం ఉంటే, ముందుగా 112 కి కాల్ చేయండి. అది అత్యవసర నంబర్. ప్రమాదానికి దూరంగా ఉండండి. "
             "మీ ఫిర్యాదు కార్యాలయానికి అత్యవసరంగా నమోదు అవుతుంది.",
    "hi-IN": "अगर अभी किसी को खतरा है, तो पहले 112 पर कॉल करें। यह आपातकालीन नंबर है। खतरे से दूर रहें। "
             "आपकी शिकायत कार्यालय के लिए अत्यावश्यक दर्ज की जाएगी।",
    "kn-IN": "ಈಗ ಯಾರಿಗಾದರೂ ಅಪಾಯವಿದ್ದರೆ, ಮೊದಲು 112 ಗೆ ಕರೆ ಮಾಡಿ. ಅದು ತುರ್ತು ಸಂಖ್ಯೆ. ಅಪಾಯದಿಂದ ದೂರವಿರಿ. "
             "ನಿಮ್ಮ ದೂರನ್ನು ಕಚೇರಿಗೆ ತುರ್ತು ಎಂದು ದಾಖಲಿಸಲಾಗುತ್ತದೆ.",
}


def danger(text: str | None) -> bool:
    return bool(text and _RE.search(text))


def line(lang: str) -> str:
    return _LINE.get(lang) or _LINE["en-IN"]
