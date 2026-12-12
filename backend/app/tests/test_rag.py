"""Knowledge base: how documents are cut, how the two searches are joined, and when the model is not asked."""
import pytest

from app import config
from app.services import i18n, rag, store


def _sentences(text):
    return [s for s in text.replace("\n", " ").replace("।", "।|").replace(".", ".|").split("|") if s.strip()]


@pytest.mark.parametrize("sentence", ["పింఛను కోసం ఆధార్ కార్డు {} తీసుకురండి.", "पेंशन के लिए आधार कार्ड {} लाइए।"])
def test_long_text_is_cut_between_sentences_and_repeats_the_last_ones(sentence):
    text = " ".join(sentence.format(n) for n in range(200))
    parts = rag.chunks(text)
    whole = {s.strip() for s in _sentences(text)}
    assert len(parts) > 2
    for a, b in zip(parts, parts[1:]):
        assert len(a.split()) <= rag.CHUNK_WORDS + rag.OVERLAP_WORDS
        assert {s.strip() for s in _sentences(a)} <= whole  # no sentence is cut
        first = _sentences(b)[0].strip()
        assert first in a and _sentences(a)[-1].strip() in b  # the overlap
    assert all(any(s in p for p in parts) for s in whole)  # nothing is lost


def test_faq_stays_whole_and_lists_rows_and_headings_are_kept():
    faq = "Question: When is the office open?\n\nAnswer: From 10 to 5. Closed on Sunday."
    assert rag.chunks(faq) == [faq]
    lines = [f"- Document {n}. Bring the original and one copy." for n in range(60)] + [f"Fee {n} | Rs. {n} | MRO" for n in range(60)]
    parts = rag.chunks("Who comes first.\n\nDocuments required:\n" + "\n".join(lines))
    assert len(parts) > 1
    assert all(any(line in p.split("\n") for p in parts) for line in lines)
    assert all("Documents required:" in p for p in parts)
    filler = "One two three four five. " * 75
    assert not rag.chunks(f"{filler}\n\nFees:\n\nThe fee is ten rupees for every copy.")[0].endswith("Fees:")
    assert rag.chunks("  \n\n ") == []
    assert max(len(p.split()) for p in rag.chunks("word " * 2000)) <= rag.CHUNK_WORDS + rag.OVERLAP_WORDS


@pytest.fixture
def kb(monkeypatch):
    """A small corpus; `kb(hits)` sets what the vector search returns as {id: similarity}."""
    rows = [(1, "pension", "Old age pension: bring the Aadhaar card"), (2, "roads", "Road repair and potholes"),
            (3, "order", "G.O. 1187 gives 50,000 rupees for a house"), (4, "te", "పింఛను కోసం ఆధార్ కార్డు తీసుకురండి।")]
    monkeypatch.setattr(store, "kb_fingerprint", lambda: object())
    monkeypatch.setattr(store, "kb_all", lambda: rows)
    monkeypatch.setattr(rag, "embed", lambda *_: [0.0])
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(config, "USE_LLM", True)
    asked = []
    monkeypatch.setattr(rag, "json_call", lambda system, *_, **__: asked.append(system) or rag.Answer(answer="Bring the Aadhaar card."))

    def set_hits(sims):
        monkeypatch.setattr(store, "search_chunks", lambda *_: [(*rows[i - 1], s) for i, s in sims.items()])
        return asked
    return set_hits


def test_both_searches_are_fused_by_rank(kb):
    kb({2: 0.70, 1: 0.69, 3: 0.4})
    hits = rag.search("old age pension aadhaar")
    assert [(h["source"], h["by"], h["score"]) for h in hits] == [("pension", "both", 0.69), ("roads", "meaning", 0.7), ("order", "meaning", 0.4)]


def test_exact_words_are_found_when_the_vectors_miss(kb):
    kb({2: 0.3})
    top = rag.search("What is G.O. 1187?")[0]
    assert (top["source"], top["by"], top["score"], top["used"]) == ("order", "words", 0.0, True)
    assert rag.search("50000 rupees")[0]["source"] == "order"
    assert rag.search("ఆధార్\u200c కార్డు తీసుకురండి")[0]["source"] == "te"  # a stray joiner and the danda do not matter


def test_the_model_is_asked_only_with_a_close_document(kb):
    asked = kb({1: 0.5, 2: 0.48})
    assert rag.answer("Who won the cricket match?", "en-IN") == i18n.ui("en-IN", "rag_unknown") and not asked
    kb({1: 0.74, 2: 0.48})
    assert rag.answer("బామ్మకు డబ్బు", "te-IN") == "Bring the Aadhaar card."
    assert "[pension]" in asked[0] and "[roads]" not in asked[0]


def test_words_still_answer_when_embedding_fails(kb, monkeypatch):
    kb({})
    monkeypatch.setattr(rag, "embed", lambda *_: 1 / 0)
    assert rag.answer("old age pension", "en-IN") == "Bring the Aadhaar card."
    with pytest.raises(ZeroDivisionError):
        rag.search("cricket")


def test_new_cutting_rules_index_again_but_a_removed_document_stays_removed(monkeypatch):
    settings, done = {"kb_hash:kept": "old", "kb_hash:removed": "old"}, []
    monkeypatch.setattr(rag, "builtin_sources", lambda: {"kept": "a", "removed": "b", "new": "c"})
    monkeypatch.setattr(store, "kb_sources", lambda: [{"source": "kept"}, {"source": "upload"}])
    monkeypatch.setattr(store, "kb_text", lambda s: f"text of {s}")
    monkeypatch.setattr(store, "get_setting", lambda k, d=None: settings.get(k, d))
    monkeypatch.setattr(store, "set_setting", settings.__setitem__)
    monkeypatch.setattr(rag, "ingest", lambda name, text: done.append((name, text)) or 1)
    assert rag.sync_changed() == ["kept", "new"]
    assert rag.sync_changed() == []
    done.clear()
    assert rag.reindex_all()["failed"] == []
    assert sorted(done) == [("kept", "a"), ("new", "c"), ("removed", "b"), ("upload", "text of upload")]
