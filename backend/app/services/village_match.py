"""Fuzzy-match spoken place names against data/villages.json."""
import difflib

from app.config import VILLAGES

_SUFFIXES = ("గ్రామం", "గ్రామము", "మండలం", "జిల్లా", "village", "mandal", "district", "ఊరు")


def _clean(s: str) -> str:
    s = s.strip().strip(".,!?")
    for suf in _SUFFIXES:
        if s.lower().endswith(suf):
            s = s[: -len(suf)].strip()
    return s


def match(kind: str, spoken: str, lang: str = "te-IN") -> dict | None:
    """kind: village | mandal | district. Returns the best villages.json row or None."""
    q = _clean(spoken).lower()
    if not q:
        return None
    best, best_score = None, 0.0
    for row in VILLAGES:
        for name in (row[kind], row[f"{kind}_en"]):
            score = difflib.SequenceMatcher(None, q, name.lower()).ratio()
            if score > best_score and q[:1] == name.lower()[:1]:
                best, best_score = row, score
    return best if best_score >= 0.82 else None


def choices(kind: str, village: str | None = None, lang: str = "te-IN") -> list[str]:
    village_cols = ("village", "village_en")
    rows = [r for r in VILLAGES if not village or village in (r[c] for c in village_cols)] or VILLAGES
    col = kind if lang == "te-IN" else f"{kind}_en"
    return list(dict.fromkeys(r[col] for r in rows))[:6]


if __name__ == "__main__":
    assert match("village", "రామాపురం గ్రామం")["village"] == "రామాపురం"
    assert match("village", "Ramapuram")["village"] == "రామాపురం"
    assert match("village", "సీతరాంపురం")["village"] == "సీతారాంపురం"
    assert match("village", "ఏదో కొత్త ఊరు") is None
    print("ok")
