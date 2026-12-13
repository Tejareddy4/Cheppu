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
    monkeypatch.setattr(rag, "public_sources", lambda: {})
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


def test_published_forms_answer_without_embedding_credentials(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "USE_LLM", True)
    monkeypatch.setattr(store, "list_templates", lambda active_only=False: [
        {"id": "form1", "title": "Orchard registration", "active": True,
         "data": {"office": "Agriculture office", "documents": ["Land record"], "fields": []}},
    ] if active_only else [])
    monkeypatch.setattr(rag, "embed", lambda *_: pytest.fail("No embedding credentials: do not call the provider"))
    prompts = []
    monkeypatch.setattr(rag, "json_call", lambda system, *_, **__: prompts.append(system) or rag.Answer(answer="Bring your land record."))
    assert rag.answer("Orchard registration documents", "en-IN") == "Bring your land record."
    assert "Land record" in prompts[0]


def test_current_public_records_replace_stale_vectors_and_include_meeting_status(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(rag, "embed", lambda *_: [0.0])
    monkeypatch.setattr(store, "kb_fingerprint", lambda: "unchanged")
    old = [(1, "Notice: live", "Orchard grant closes in May"), (2, "Notice: deleted", "Orchard grant closes in June")]
    monkeypatch.setattr(store, "kb_all", lambda: old)
    monkeypatch.setattr(store, "search_chunks", lambda *_: [(*row, 0.9) for row in old])
    notice = {"id": "live", "kind": "notification", "title": "Orchard grant", "date": "2026-01-01", "body": "Applications close in July."}
    monkeypatch.setattr(store, "list_notices", lambda: [notice])
    monkeypatch.setattr(store, "list_meetings", lambda: [
        {"id": "old", "name": "Orchard meeting", "date": "2001-01-01", "time": "10:00", "description": "Archive", "agenda": []},
        {"id": "new", "name": "Orchard meeting", "date": "2099-01-01", "time": "10:00", "description": "New meeting", "agenda": []},
    ])
    hits = rag.search("Orchard grant")
    assert any("July" in h["text"] for h in hits)
    assert all("May" not in h["text"] and "June" not in h["text"] for h in hits)
    assert all(h["source"] != "Notice: deleted" for h in hits)
    notice["body"] = "Applications close in August."
    assert any("August" in h["text"] for h in rag.search("Orchard grant"))
    docs = rag.builtin_sources()
    meetings = [text for source, text in docs.items() if source.startswith("Meeting:")]
    assert len(meetings) == 2
    assert any("Past meeting" in text for text in meetings)
    assert any("Upcoming meeting" in text for text in meetings)


def test_blank_model_answer_uses_localized_handoff(kb, monkeypatch):
    kb({1: 0.8})
    monkeypatch.setattr(rag, "json_call", lambda *_, **__: rag.Answer(answer=" \n "))
    assert rag.answer("old age pension", "te-IN") == i18n.ui("te-IN", "rag_unknown")


def test_unpublished_forms_and_deleted_records_cannot_survive_in_vectors(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(rag, "embed", lambda *_: [0.0])
    monkeypatch.setattr(store, "list_templates", lambda active_only=False: [] if active_only else [
        {"id": "draft", "title": "Secret draft grant", "active": False, "data": {}},
    ])
    stale = [(50, "Form: draft", "Secret draft grant"), (51, "checklist:tpl_draft", "Secret draft grant")]
    monkeypatch.setattr(store, "kb_all", lambda: stale)
    monkeypatch.setattr(store, "kb_fingerprint", lambda: "stale-draft")
    monkeypatch.setattr(store, "search_chunks", lambda *_: [(*row, 0.99) for row in stale])
    assert not any("Secret draft" in h["text"] for h in rag.search("Secret draft grant"))


def test_meeting_index_uses_stable_id_and_current_public_document(monkeypatch):
    from app.api import admin

    saved, removed = [], []
    monkeypatch.setattr(admin, "_kb_ready", lambda: True)
    monkeypatch.setattr(store, "PG", True)
    monkeypatch.setattr(store, "kb_delete", removed.append)
    monkeypatch.setattr(rag, "ingest", lambda source, text: saved.append((source, text)) or 1)
    m = {"id": "abc", "name": "Gram Sabha", "date": "2099-01-01", "time": "10:00", "description": "Water review", "agenda": []}
    admin._index_meeting(m, old_name="Old title")
    assert saved == [("Meeting: abc", rag.meeting_doc(m))]
    assert set(removed) == {"Meeting: Gram Sabha", "Meeting: Old title"}


def test_published_form_description_is_in_the_answers(monkeypatch):
    """"Cheyutha pension" finds the uploaded form by what the office wrote about it, not only by its file name."""
    form = {"id": "cheyutha", "title": "Form 7", "data": {"description": " Cheyutha pension for weavers and toddy tappers ", "office": "MPDO",
                                                          "documents": ["Aadhaar card"], "fields": [{"question_en": "Your name?"}]}}
    monkeypatch.setattr(store, "list_templates", lambda active_only=False: [form])
    doc = rag.public_sources()["Form: cheyutha"]
    assert "About this form: Cheyutha pension for weavers and toddy tappers\n" in doc and doc.startswith("Published form: Form 7\n")
    monkeypatch.setattr(store, "list_templates", lambda active_only=False: [{**form, "data": {**form["data"], "description": ""}}])
    assert "About this form" not in rag.public_sources()["Form: cheyutha"]
