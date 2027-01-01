"""The RAG wiring, with the fake model (no network, no key). Answer quality is measured
separately by scripts/eval.py against the real model."""
import re
import pytest
from fastapi.testclient import TestClient

from app import main
from app.llm import FakeProvider, ModelError
from app.rag import Pipeline


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr("app.rag.CACHE_DIR", tmp_path)
    monkeypatch.setattr(main, "pipeline", Pipeline(FakeProvider()))
    return TestClient(main.app)


def test_health_reports_model(client):
    assert client.get("/health").json()["model_connected"] is True


def test_new_ticket_is_analyzed_with_real_pages(client):
    t = client.post("/tickets", json={"text": "Verify to PACS fails with AQ-104 Association rejected", "product_version": "4.2.3", "opened_by": "dana"}).json()
    assert t["model_connected"] and t["analyzed_at"] and t["answer_by"] == "model"
    assert t["category"] in main.CATEGORIES and t["urgency"] in {"low", "medium", "high", "critical"}
    assert len(t["retrieved"]) == 6
    # sources come from chunk metadata, and the [cN] markers became readable citations
    assert t["sources"] and all(s["page"] > 0 for s in t["sources"])
    assert "[c" not in t["answer"] and ", p. " in t["answer"]
    # the error code is an exact string, keyword search must bring it into the top chunks
    assert any(r["title"].startswith("AQ-104") for r in t["retrieved"])


def test_clinical_question_is_not_answered(client):
    t = client.post("/tickets", json={"text": "לפי ה-QCA יש היצרות של 68%. זה מצדיק לשים סטנט?", "product_version": "4.2.3", "opened_by": "dana"}).json()
    assert t["category"] == "clinical_question" and t["answer_status"] == "clinical"
    assert t["escalation_suggested"] == "clinical" and t["sources"] == []
    assert "הרופא המטפל" in t["answer"]


def test_sample_ticket_analyzed_on_open_and_related_uses_retrieval(client):
    d = client.get("/tickets/T03").json()
    assert d["analyzed_at"] and d["related"]["mode"] == "hybrid" and d["related"]["results"]


def test_agent_answer_is_not_overwritten(client):
    tid = client.post("/tickets", json={"text": "The workstation is slow after Windows update", "product_version": "4.2.3", "opened_by": "dana"}).json()["id"]
    client.patch(f"/tickets/{tid}", json={"answer": "my own answer"})
    t = client.post(f"/tickets/{tid}/analyze").json()
    assert t["answer"] == "my own answer" and t["answer_by"] == "agent" and t["sources"]


def test_model_error_keeps_ticket(client, monkeypatch):
    def boom(*a, **k):
        raise ModelError("HTTP 429")
    monkeypatch.setattr(main.pipeline.provider, "generate_json", boom)
    r = client.post("/tickets", json={"text": "AQ-203 after motherboard replacement", "product_version": "4.2.3", "opened_by": "dana"})
    assert r.status_code == 200
    t = r.json()
    assert t["analysis_error"] and t["category"] is None and t["answer"] == ""


def test_kb_search_hybrid(client):
    r = client.get("/kb/search", params={"q": "AQ-203"}).json()
    assert r["mode"] == "hybrid" and r["results"][0]["title"].startswith("AQ-203")


def test_reanalyze_without_model():
    main_pipeline = main.pipeline
    main.pipeline = None
    try:
        c = TestClient(main.app)
        assert c.post("/tickets/T01/analyze").status_code == 503
        assert c.get("/kb/search", params={"q": "AQ-203"}).json()["mode"] == "keyword"
    finally:
        main.pipeline = main_pipeline


def test_marker_replacement():
    refs = {"c1": {"doc_id": "guide", "doc": "G", "page": 12}, "c2": {"doc_id": "release_notes", "doc": "R", "page": 4}}
    out = Pipeline._replace_markers("Do X [c1]. Then Y [c1, c2].\nZ [c9]", refs)
    assert out == "Do X (User and Service Guide, p. 12). Then Y (User and Service Guide, p. 12; Release Notes 4.2, p. 4).\nZ"


def test_daily_cap(monkeypatch):
    from app.llm import GeminiProvider
    monkeypatch.setenv("MAX_MODEL_CALLS_PER_DAY", "1")
    g = GeminiProvider("test-key")
    g._count_call()
    with pytest.raises(ModelError):
        g._count_call()


def test_index_keeps_finished_batches_and_falls_back_to_keywords():
    from app import rag
    from app.llm import FakeProvider, ModelError

    class Flaky(FakeProvider):
        name = "flaky-test"
        calls = 0

        def embed(self, texts, kind):
            Flaky.calls += 1
            if kind == "document" and Flaky.calls == 2:
                raise ModelError("HTTP 429: quota")
            return super().embed(texts, kind)

    rag.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = rag.Pipeline(Flaky())
    for f in rag.CACHE_DIR.glob("*.npy"):
        if p.index._cache_path() == f:
            f.unlink()
    out = p.retrieve("AQ-104 export failed")  # index fails on batch 2: keyword-only results
    assert out and all(r["cosine"] == 0.0 for r in out)
    done = len(p.index._done)
    assert done == 25
    p.index._failed_at = -1e9  # pretend the wait has passed
    m = p.index.ensure()
    assert m.shape[0] == len(p.kb.chunks)


def test_gemini_falls_back_when_main_model_is_overloaded(monkeypatch):
    import httpx
    from app import llm

    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if "gemini-3.5-flash-lite" in request.url.path:
            return httpx.Response(503, json={"error": {"message": "overloaded"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]})

    g = llm.GeminiProvider("test-key")
    g.min_gap = 0
    g._client = httpx.Client(transport=httpx.MockTransport(handler))
    assert g.generate_json("s", "u", {"type": "object"}) == {"a": 1}
    assert sum("3.5-flash-lite" in p for p in seen) == 3  # one try + two retries
    assert seen[-1].endswith("gemini-3.1-flash-lite:generateContent")
    assert g.model_label().startswith("gemini-3.1-flash-lite")


def test_language_check_catches_english_reply_and_stray_scripts():
    from app.rag import _language_problem
    assert _language_problem("1. Install the driver (User and Service Guide, p. 13).", "he")
    assert _language_problem("מספר הסיย리 של ה-workstation", "he")
    assert not _language_problem("1. התקן מחדש את ה-driver של ספק הכרטיס (User and Service Guide, p. 13).", "he")
    assert not _language_problem("1. Install the driver (User and Service Guide, p. 13).", "en")


def test_english_draft_for_hebrew_ticket_is_asked_again(monkeypatch):
    from app import rag
    from app.llm import FakeProvider

    class EnglishFirst(FakeProvider):
        calls = 0

        def generate_json(self, system, user, schema):
            if "category" in schema.get("properties", {}):
                return {"reason": "x", "needs_medical_judgement": False, "category": "performance_crash",
                        "impact": "partial", "procedure_in_progress": False, "measurements_may_be_wrong": False,
                        "search_query": "AQ-909"}
            EnglishFirst.calls += 1
            if EnglishFirst.calls == 1:
                return {"status": "answered", "answer": "Reinstall the graphics driver [c1].", "used_chunks": ["c1"]}
            return {"status": "answered", "answer": "התקן מחדש את ה-driver של הגרפיקה [c1].", "used_chunks": ["c1"]}

    a = rag.Pipeline(EnglishFirst()).analyze("התוכנה איטית ויש AQ-909", "he")
    assert EnglishFirst.calls == 2 and a.answer.startswith("התקן")


def test_language_check_catches_greek():
    from app.rag import _language_problem
    assert _language_problem("פתחו את הגραפי ולחצו שמירה", "Hebrew")


def test_urgency_follows_the_severity_table():
    from app.rag import urgency_from_facts as u
    assert u("blocked", True, False) == "critical"   # frozen with a patient on the table
    assert u("partial", False, True) == "critical"   # measurements may be wrong
    assert u("blocked", False, False) == "high"      # images do not arrive, license blocks work
    assert u("partial", False, False) == "medium"    # reports must be sent to PACS manually
    assert u("none", False, False) == "low"          # a question
    assert u("none", True, False) == "low"           # a question during a case is still a question


def test_clinical_label_needs_medical_judgement(monkeypatch):
    p = Pipeline(FakeProvider())
    monkeypatch.setattr(p.provider, "generate_json", lambda *a, **k: {
        "reason": "asks whether the product reads cardiac CT", "needs_medical_judgement": False,
        "category": "clinical_question", "impact": "none", "procedure_in_progress": False,
        "measurements_may_be_wrong": False, "search_query": "cardiac CT supported"})
    out = p.classify("does it read cardiac CT?")
    assert out["category"] == "other" and out["urgency"] == "low"


def test_referenced_section_is_added_to_the_passages():
    p = Pipeline(FakeProvider())
    by_id = {c["id"]: c for c in p.kb.chunks}
    pointer = by_id["guide-88"]  # 11.7: "Request a license transfer (section 5.5)"
    extra = p.referenced_sections([pointer])
    assert [c["section"].split(" ")[0] for c in extra] == ["5.5"]
    # nothing is added when retrieval already brought the section
    assert p.referenced_sections([pointer, extra[0]]) == []


def test_language_check_catches_georgian_and_keeps_hebrew_latin():
    from app.rag import _language_problem
    assert _language_problem("ארტריקי שומר את התמונות", "he")
    assert not _language_problem("פתחו את Tools > Receive Log ובדקו את AQ-903, café", "he")


def test_reference_to_a_given_section_is_linked():
    p = Pipeline(FakeProvider())
    by_id = {c["id"]: c for c in p.kb.chunks}
    refs = {"c1": by_id["guide-88"], "c2": by_id["guide-27"]}
    assert "section 5.5, given in passage [c2]" in p._link_references(by_id["guide-88"], refs)
    assert p._link_references(by_id["guide-27"], refs) == by_id["guide-27"]["text"]


def test_section_index_lists_guide_and_release_note_sections():
    p = Pipeline(FakeProvider())
    assert p.sections["6.5"]["title"] == "Automatic sign-out"
    assert p.sections["RN 3"]["title"].startswith("Release notes: ")
    assert p.sections["12.1"]["chunk"]["id"] == "guide-90"


class PicksSections(FakeProvider):
    """Triage that picks sections, one of them not in the list."""

    def generate_json(self, system, user, schema):
        out = super().generate_json(system, user, schema)
        if "likely_sections" in schema.get("properties", {}):
            assert "<manual_sections>" in user and "6.5: Automatic sign-out" in user
            out["likely_sections"] = ["6.5", "99.9", "6.5", "11.3"]
        return out


def test_classify_keeps_only_listed_sections():
    out = Pipeline(PicksSections()).classify("why do I keep getting thrown out")
    assert out["likely_sections"] == ["6.5", "11.3"]


def test_picked_sections_and_contact_details_are_added_once():
    p = Pipeline(FakeProvider())
    by_id = {c["id"]: c for c in p.kb.chunks}
    retrieved = [by_id["guide-87"]]  # 11.6, not the sections triage picked
    added = [p._key(c) for c in p.picked_sections(retrieved, ["6.5", "11.3"])]
    assert added == ["6.5", "11.3", "12.1"]
    # a section retrieval already brought is not added again
    assert [p._key(c) for c in p.picked_sections([by_id["guide-90"]], ["6.5"])] == ["6.5"]


class SeesPassages(FakeProvider):
    seen = ""

    def generate_json(self, system, user, schema):
        if "status" in schema.get("properties", {}):
            SeesPassages.seen = user
        return super().generate_json(system, user, schema)


def test_answer_step_gets_the_picked_section():
    p = Pipeline(SeesPassages())
    by_id = {c["id"]: c for c in p.kb.chunks}
    p.draft_answer("why do I keep getting thrown out", "en", [by_id["guide-87"]], picked=["6.5"])
    assert "section 6.5 Automatic sign-out" in SeesPassages.seen
    assert "section 12.1 Before you contact support" in SeesPassages.seen


class RefusesFirst(FakeProvider):
    """Draft says "not in docs"; the second look marks passages as helping or not; the retry answers if allowed."""

    def __init__(self, helps: bool, retry_answers: bool = True, first_answers: bool = False):
        super().__init__()
        self.helps, self.retry_answers, self.first_answers = helps, retry_answers, first_answers
        self.answer_calls = self.check_calls = 0

    def generate_json(self, system, user, schema):
        props = schema.get("properties", {})
        if "passages" in props:
            self.check_calls += 1
            ids = re.findall(r"\[(c\d+)\]", user)
            return {"passages": [{"id": i, "helps": self.helps and i == "c1", "part": "backup"} for i in ids]
                    + [{"id": "c99", "helps": True, "part": "made up"}]}
        if "status" in props:
            self.answer_calls += 1
            if self.first_answers:
                return {"status": "partial", "answer": "Run a backup by hand [c1].", "used_chunks": ["c1"]}
            if self.answer_calls == 1 or not self.retry_answers:
                return {"status": "not_in_docs", "answer": "Not in the documentation.", "used_chunks": []}
            hint = user.split("</ticket>")[-1]
            assert "[c1] backup" in hint and "c99" not in hint
            return {"status": "partial", "answer": "Run a backup by hand [c1].", "used_chunks": ["c1"]}
        return super().generate_json(system, user, schema)


def _backup_chunk(p):
    return next(c for c in p.kb.chunks if c["section"].startswith("9.4"))


def test_second_look_finds_a_passage_and_the_draft_is_asked_again():
    prov = RefusesFirst(helps=True)
    p = Pipeline(prov)
    out = p.draft_answer("our database backup failed last night", "en", [_backup_chunk(p)])
    assert prov.check_calls == 1 and prov.answer_calls == 2
    assert out["status"] == "partial" and out["sources"][0]["page"] == _backup_chunk(p)["page"]


def test_retry_that_still_finds_nothing_keeps_not_in_docs():
    prov = RefusesFirst(helps=True, retry_answers=False)
    p = Pipeline(prov)
    out = p.draft_answer("our database backup failed last night", "en", [_backup_chunk(p)])
    assert prov.answer_calls == 2 and out["status"] == "not_in_docs"


def test_no_retry_when_the_second_look_finds_nothing():
    prov = RefusesFirst(helps=False)
    p = Pipeline(prov)
    out = p.draft_answer("can the menus be in Hebrew", "en", [p.kb.chunks[0]])
    assert prov.check_calls == 1 and prov.answer_calls == 1 and out["status"] == "not_in_docs"


def test_no_second_look_when_the_draft_answers():
    prov = RefusesFirst(helps=True, first_answers=True)
    p = Pipeline(prov)
    out = p.draft_answer("our database backup failed last night", "en", [_backup_chunk(p)])
    assert prov.check_calls == 0 and out["status"] == "partial"


def test_second_look_also_checks_sections_triage_picked():
    prov = RefusesFirst(helps=False)
    p = Pipeline(prov)
    seen = []
    orig = prov.generate_json

    def spy(system, user, schema):
        if "passages" in schema.get("properties", {}):
            seen.append(user)
        return orig(system, user, schema)
    prov.generate_json = spy
    others = [c for c in p.kb.chunks if c["doc_id"] == "guide" and not c["section"].startswith(("9.4", "12.1"))][:3]
    p.draft_answer("our database backup failed last night", "en", others, picked=["9.4"])
    assert seen and "Database backup" in seen[0]


class EmptyPartial(RefusesFirst):
    """First draft says "partial" but cites nothing; that counts as not in docs and gets the second look."""

    def generate_json(self, system, user, schema):
        props = schema.get("properties", {})
        if "status" in props and "passages" not in props and self.answer_calls == 0:
            self.answer_calls += 1
            return {"status": "partial", "answer": "The docs do not cover every case, send more details.",
                    "used_chunks": []}
        return super().generate_json(system, user, schema)


def test_partial_with_no_sources_counts_as_not_in_docs_and_gets_a_second_look():
    prov = EmptyPartial(helps=True)
    p = Pipeline(prov)
    out = p.draft_answer("our database backup failed last night", "en", [_backup_chunk(p)])
    assert prov.check_calls == 1 and prov.answer_calls == 2
    assert out["status"] == "partial" and out["sources"]


def test_partial_with_no_sources_and_nothing_found_is_not_in_docs():
    prov = EmptyPartial(helps=False)
    p = Pipeline(prov)
    out = p.draft_answer("can the menus be in Hebrew", "en", [p.kb.chunks[0]])
    assert out["status"] == "not_in_docs" and not out["sources"]


class BareRequest(RefusesFirst):
    """First draft only asks for details and cites nothing."""

    def generate_json(self, system, user, schema):
        props = schema.get("properties", {})
        if "status" in props and "passages" not in props and self.answer_calls == 0:
            self.answer_calls += 1
            return {"status": "needs_more_info", "answer": "Please send the exact error and the version.",
                    "used_chunks": []}
        return super().generate_json(system, user, schema)


def test_bare_request_for_details_gets_a_second_look():
    prov = BareRequest(helps=True)
    p = Pipeline(prov)
    out = p.draft_answer("our database backup failed last night", "en", [_backup_chunk(p)])
    assert prov.check_calls == 1 and out["status"] == "partial" and out["sources"]


def test_bare_request_stays_when_nothing_helps():
    prov = BareRequest(helps=False)
    p = Pipeline(prov)
    out = p.draft_answer("it does not work", "en", [p.kb.chunks[0]])
    assert prov.check_calls == 1 and out["status"] == "needs_more_info"


class RecordsAnswerPrompt(FakeProvider):
    def __init__(self):
        super().__init__()
        self.answer_users = []

    def generate_json(self, system, user, schema):
        if "status" in schema.get("properties", {}) and "passages" not in schema.get("properties", {}):
            self.answer_users.append(user)
        return super().generate_json(system, user, schema)


def _live_chunk(p):
    return next(c for c in p.kb.chunks if c["section"].startswith("11.5"))


def test_live_procedure_section_left_out_when_no_procedure_runs():
    prov = RecordsAnswerPrompt()
    p = Pipeline(prov)
    p.draft_answer("the software freezes when I export", "en", [_live_chunk(p), _backup_chunk(p)], False)
    assert "section 11.5" not in prov.answer_users[0] and "section 9.4" in prov.answer_users[0]


def test_live_procedure_section_kept_when_a_procedure_runs():
    prov = RecordsAnswerPrompt()
    p = Pipeline(prov)
    p.draft_answer("frozen with a patient on the table", "en", [_live_chunk(p)], True)
    assert "section 11.5" in prov.answer_users[0]


def test_english_sentence_inside_hebrew_reply_is_a_problem():
    from app.rag import _language_problem
    p = _language_problem("הסיבות: 1. Cache disk almost full or on a mechanical disk. 2. אנטי וירוס", "he")
    assert "still in English" in p and "Cache disk" in p
    # menu paths, error codes and citations stay allowed
    assert not _language_problem("פתחו את Settings > Storage > Back up database ובדקו AQ-901 "
                                 "(User and Service Guide, p. 11).", "he")


def test_stray_letter_problem_names_the_word():
    from app.rag import _language_problem
    assert '"גיبוי"' in _language_problem("יוצר קובץ גיبוי בתיקייה", "he")


class StrayTwice(FakeProvider):
    """Draft has a stray letter twice, then comes back clean."""

    def __init__(self, clean_on: int):
        super().__init__()
        self.calls, self.clean_on = 0, clean_on

    def generate_json(self, system, user, schema):
        props = schema.get("properties", {})
        if "status" in props and "passages" not in props:
            self.calls += 1
            text = "יוצר קובץ גיבוי [c1]" if self.calls >= self.clean_on else "יוצר קובץ גיبוי [c1]"
            return {"status": "partial", "answer": text, "used_chunks": ["c1"]}
        return super().generate_json(system, user, schema)


def test_language_retry_gets_a_second_chance():
    prov = StrayTwice(clean_on=3)
    p = Pipeline(prov)
    out = p.draft_answer("הגיבוי נכשל", "he", [_backup_chunk(p)])
    assert prov.calls == 3 and "ب" not in out["answer"]


def test_language_retries_are_capped():
    prov = StrayTwice(clean_on=99)
    p = Pipeline(prov)
    p.draft_answer("הגיבוי נכשל", "he", [_backup_chunk(p)])
    assert prov.calls == 3


def test_arabic_letters_inside_hebrew_words_are_replaced_as_a_last_resort():
    from app.rag import _fix_arabic_in_hebrew_words
    assert _fix_arabic_in_hebrew_words("פתחו Tools > Send Queue وبדקו קובץ גיبוי לשניצול") == \
        "פתחו Tools > Send Queue ובדקו קובץ גיבוי לשניצול"
    assert _fix_arabic_in_hebrew_words("ملف") == "ملف"  # a word with no Hebrew is left alone


def test_stray_letter_fixed_when_retries_fail():
    prov = StrayTwice(clean_on=99)
    p = Pipeline(prov)
    out = p.draft_answer("הגיבוי נכשל", "he", [_backup_chunk(p)])
    assert "גיבוי" in out["answer"] and "ب" not in out["answer"]


def test_cut_reply_is_caught():
    from app.rag import _cut_problem, _draft_problem
    # dev run 18, N50: the reply stopped mid-word after the first step
    assert _cut_problem("1. במחשב הישן, ודא ש-Send Queue ריק (Tools > Send Queue), כך ששום דו")
    assert _cut_problem("1. Open Settings > Storage [c1]. 2. Choose an age,")
    assert _cut_problem("Restart the service [c2] and then -")
    assert not _cut_problem("1. Open Settings > Storage [c1].")
    assert not _cut_problem("Restart ArteriQ [c1]")
    assert not _cut_problem("מהו קוד השגיאה המדויק?")
    assert not _cut_problem("Click Help > License > Refresh (Release Notes 4.2, p. 4).")
    assert not _cut_problem("")
    assert _draft_problem("Reinstall the driver [c1]. Then the", "en")


def test_cut_draft_is_asked_again():
    from app import rag
    from app.llm import FakeProvider

    class CutFirst(FakeProvider):
        calls = 0

        def generate_json(self, system, user, schema):
            if "category" in schema.get("properties", {}):
                return {"reason": "x", "needs_medical_judgement": False, "category": "licensing",
                        "impact": "blocked", "procedure_in_progress": False, "measurements_may_be_wrong": False,
                        "search_query": "AQ-203 hardware ID mismatch"}
            CutFirst.calls += 1
            if CutFirst.calls == 1:
                return {"status": "partial", "answer": "1. במחשב הישן, ודא ש-Send Queue ריק [c1], כך ששום דו",
                        "used_chunks": ["c1"]}
            if "middle of a sentence" not in user:
                raise AssertionError("the retry should say why the draft was rejected")
            return {"status": "partial", "answer": "1. במחשב הישן, ודא ש-Send Queue ריק [c1].", "used_chunks": ["c1"]}

    a = rag.Pipeline(CutFirst()).analyze("קיבלתי מחשב חדש ולא מצליח להיכנס למערכת", "he")
    assert CutFirst.calls == 2 and a.answer.rstrip().endswith(".")


def test_v05_stopgap_rule_is_kept():
    # Run 19 tried extra prompt rules for N49, N51 and H44. They did not fix those tickets and broke T24
    # and H45, so they were taken out; the V05 rule from run 17 must stay.
    from app.rag import ANSWER_SYSTEM
    assert "do not add steps meant for a\n     different situation as a stopgap" in ANSWER_SYSTEM


def test_second_look_matches_picked_sections_with_their_document_prefix():
    """Picked keys carry the document ("IT 4.1", "KA 4.1"); a bare "4.1" is the User Guide only. Comparing the bare
    section number used to miss IT/KA/RN picks and pull in other documents' 4.1 (review, Jan 1 2027)."""
    prov = RefusesFirst(helps=False)
    p = Pipeline(prov)
    sent = []
    orig = prov.generate_json

    def spy(system, user, schema):
        if "passages" in schema.get("properties", {}):
            sent.append(set(re.findall(r"\[(c\d+)\]", user)))
        return orig(system, user, schema)
    prov.generate_json = spy
    by = lambda doc, num: next(c for c in p.kb.chunks if c["doc_id"] == doc and p._key(c) == num)  # noqa: E731
    fillers = [c for c in p.kb.chunks if c["doc_id"] == "guide" and not c["section"].startswith("4.")][:2]
    it41 = by("it_guide", "IT 4.1")
    ug41 = next((c for c in p.kb.chunks if c["doc_id"] == "guide" and p._key(c) == "4.1"), None)
    refs = {f"c{n + 1}": c for n, c in enumerate(fillers + [it41] + ([ug41] if ug41 else []))}
    it_ref = next(r for r, c in refs.items() if c is it41)
    p._second_look("ticket", refs, ["IT 4.1"])
    assert it_ref in sent[-1]
    if ug41:
        ug_ref = next(r for r, c in refs.items() if c is ug41)
        assert ug_ref not in sent[-1]
        p._second_look("ticket", refs, ["4.1"])
        assert ug_ref in sent[-1] and it_ref not in sent[-1]
