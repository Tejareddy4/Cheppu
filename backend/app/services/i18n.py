"""All user-facing text per language (data/i18n.json) and script-based language detection."""
import json
import re
from contextvars import ContextVar
from functools import lru_cache

from app.config import APP_DIR, SERVICES_DIR

LANGS = ["te-IN", "hi-IN", "en-IN", "ta-IN", "kn-IN", "ml-IN", "mr-IN", "gu-IN", "bn-IN", "od-IN", "pa-IN"]
DEFAULT = "te-IN"
CHANNEL: ContextVar[str] = ContextVar("channel", default="web")  # set for one turn; on "whatsapp", ui("x") uses "wa_x" where there is one

# Unicode block -> language (Devanagari defaults to Hindi; Marathi is kept if already chosen).
_SCRIPTS = [
    ("te-IN", "ఀ", "౿"), ("hi-IN", "ऀ", "ॿ"), ("bn-IN", "ঀ", "৿"),
    ("pa-IN", "਀", "੿"), ("gu-IN", "઀", "૿"), ("od-IN", "଀", "୿"),
    ("ta-IN", "஀", "௿"), ("kn-IN", "ಀ", "೿"), ("ml-IN", "ഀ", "ൿ"),
]
FONT_FILES = {
    "te-IN": "NotoSansTelugu.ttf", "hi-IN": "NotoSansDevanagari.ttf", "bn-IN": "NotoSansBengali.ttf",
    "pa-IN": "NotoSansGurmukhi.ttf", "gu-IN": "NotoSansGujarati.ttf", "od-IN": "NotoSansOriya.ttf",
    "ta-IN": "NotoSansTamil.ttf", "kn-IN": "NotoSansKannada.ttf", "ml-IN": "NotoSansMalayalam.ttf",
}


@lru_cache(maxsize=1)
def _all() -> dict:
    """Built-in Telugu + English, overridden by the full 11-language file when present, plus each service's own text.json
    (English where a service has no text in a language yet)."""
    data = json.loads((APP_DIR / "data" / "i18n_base.json").read_text(encoding="utf-8"))
    full = APP_DIR / "data" / "i18n.json"
    if full.exists():
        data.update(json.loads(full.read_text(encoding="utf-8")))
    texts = {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in SERVICES_DIR.glob("*/text.json")}
    for code, pk in data.items():
        pk["types"] = {key: t.get(code) or t["en-IN"] for key, t in texts.items()}
    return data


def pack(lang: str | None) -> dict:
    data = _all()
    return data.get(lang or DEFAULT) or data["en-IN"]


def ui(lang: str, key: str, **kw) -> str:
    if CHANNEL.get() == "whatsapp" and f"wa_{key}" in pack(lang)["ui"]:
        key = f"wa_{key}"
    s = pack(lang)["ui"].get(key) or pack("en-IN")["ui"][key]
    return s.format(**kw) if kw else s


def letter(lang: str, key: str, **kw) -> str:
    s = pack(lang)["letter"][key]
    return s.format(**kw) if kw else s


def rtype(lang: str, key: str) -> dict:
    return pack(lang)["types"][key]


def field(lang: str, rkey: str, fkey: str) -> dict:
    return rtype(lang, rkey)["fields"][fkey]


def words(lang: str, key: str) -> list:
    """Word list for the user's language plus English and Hindi; yes/no/fine from every language (people mix them)."""
    out: list = []
    codes = LANGS if key in ("yes", "no", "fine") else [lang, "en-IN", "hi-IN"]
    for code in dict.fromkeys([lang, *codes]):
        out += pack(code)["words"][key]
    return out


def numbers(lang: str) -> dict:
    out: dict = {}
    for code in dict.fromkeys(["en-IN", "hi-IN", lang]):
        out.update({str(k).lower(): int(v) for k, v in pack(code)["words"]["numbers"].items()})
    return out


def commands(lang: str, kind: str) -> list[str]:
    out: list = []
    for code in dict.fromkeys([lang, "en-IN", "hi-IN"]):
        out += pack(code)["words"]["commands"][kind]
    return out


def field_aliases(lang: str, key: str) -> list[str]:
    out: list = []
    for code in dict.fromkeys([lang, "en-IN"]):
        out += pack(code)["words"]["field_aliases"].get(key, [])
    return out


def all_keywords(rkey: str) -> list[str]:
    return [k for code in LANGS for k in pack(code)["types"][rkey]["keywords"]]


def name(lang: str) -> str:
    return pack(lang)["name"]


def script_langs(text: str) -> set[str]:
    return {code for code, lo, hi in _SCRIPTS if any(lo <= ch <= hi for ch in text)}


def detect(text: str, current: str | None = None) -> str | None:
    """Language of an utterance from its script. Latin needs 3+ words (people say 'ok', 'yes' in any language)."""
    counts = {code: sum(lo <= ch <= hi for ch in text) for code, lo, hi in _SCRIPTS}
    code, n = max(counts.items(), key=lambda x: x[1])
    if n:
        if code == "hi-IN" and current == "mr-IN":
            return "mr-IN"
        return code
    if len(re.findall(r"[A-Za-z]{2,}", text)) >= 3:
        return "en-IN"
    return None


def lang_from_answer(text: str) -> str | None:
    """'English', 'ఇంగ్లీష్', 'हिंदी' ... -> code."""
    low = text.lower()
    for code in LANGS:
        p = pack(code)
        if p["name"].lower() in low or p["name_en"].lower() in low:
            return code
    aliases = {"en-IN": ("ఇంగ్లీష్", "इंग्लिश", "अंग्रेजी", "angrezi", "inglish"), "hi-IN": ("హిందీ", "हिंदी", "hindi")}
    for code, al in aliases.items():
        if any(a in low for a in al):
            return code
    return None


if __name__ == "__main__":
    assert detect("మా అమ్మకు పెన్షన్") == "te-IN"
    assert detect("मेरी माँ की पेंशन") == "hi-IN"
    assert detect("मेरी आईची पेन्शन", current="mr-IN") == "mr-IN"
    assert detect("ok") is None and detect("my mother pension stopped") == "en-IN"
    for code in LANGS:
        assert ui(code, "confirm_type", title="X")
    print("ok")
