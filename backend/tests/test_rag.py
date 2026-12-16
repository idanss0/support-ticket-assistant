"""The RAG wiring, with the fake model (no network, no key). Answer quality is measured
separately by scripts/eval.py against the real model."""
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
    t = client.post("/tickets", json={"text": "Verify to PACS fails with AQ-104 Association rejected"}).json()
    assert t["model_connected"] and t["analyzed_at"] and t["answer_by"] == "model"
    assert t["category"] in main.CATEGORIES and t["urgency"] in {"low", "medium", "high", "critical"}
    assert len(t["retrieved"]) == 6
    # sources come from chunk metadata, and the [cN] markers became readable citations
    assert t["sources"] and all(s["page"] > 0 for s in t["sources"])
    assert "[c" not in t["answer"] and ", p. " in t["answer"]
    # the error code is an exact string, keyword search must bring it into the top chunks
    assert any(r["title"].startswith("AQ-104") for r in t["retrieved"])


def test_clinical_question_is_not_answered(client):
    t = client.post("/tickets", json={"text": "לפי ה-QCA יש היצרות של 68%. זה מצדיק לשים סטנט?"}).json()
    assert t["category"] == "clinical_question" and t["answer_status"] == "clinical"
    assert t["escalation_suggested"] == "clinical" and t["sources"] == []
    assert "הרופא המטפל" in t["answer"]


def test_sample_ticket_analyzed_on_open_and_related_uses_retrieval(client):
    d = client.get("/tickets/T03").json()
    assert d["analyzed_at"] and d["related"]["mode"] == "hybrid" and d["related"]["results"]


def test_agent_answer_is_not_overwritten(client):
    tid = client.post("/tickets", json={"text": "The workstation is slow after Windows update"}).json()["id"]
    client.patch(f"/tickets/{tid}", json={"answer": "my own answer"})
    t = client.post(f"/tickets/{tid}/analyze").json()
    assert t["answer"] == "my own answer" and t["answer_by"] == "agent" and t["sources"]


def test_model_error_keeps_ticket(client, monkeypatch):
    def boom(*a, **k):
        raise ModelError("HTTP 429")
    monkeypatch.setattr(main.pipeline.provider, "generate_json", boom)
    r = client.post("/tickets", json={"text": "AQ-203 after motherboard replacement"})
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


class RefusesWithCovering(FakeProvider):
    """Answer step that lists a covering passage but says "not in docs"; the retry answers if allowed."""

    def __init__(self, retry_answers: bool):
        super().__init__()
        self.retry_answers = retry_answers
        self.answer_calls = 0

    def generate_json(self, system, user, schema):
        out = super().generate_json(system, user, schema)
        if "covering" in schema.get("properties", {}):
            self.answer_calls += 1
            if self.answer_calls == 1 or not self.retry_answers:
                return {"covering": [{"id": "c1", "covers": "backup"}, {"id": "c99", "covers": "made up"}],
                        "status": "not_in_docs", "answer": "Not in the documentation.", "used_chunks": []}
            assert "c1" in user.split("<ticket>")[-1] and "c99" not in user.split("<ticket>")[-1]
            return {"covering": [{"id": "c1", "covers": "backup"}], "status": "partial",
                    "answer": "Run a backup by hand [c1].", "used_chunks": ["c1"]}
        return out


def test_not_in_docs_with_covering_passages_is_asked_again():
    prov = RefusesWithCovering(retry_answers=True)
    p = Pipeline(prov)
    chunk = next(c for c in p.kb.chunks if c["section"].startswith("9.4"))
    out = p.draft_answer("our database backup failed last night", "en", [chunk])
    assert prov.answer_calls == 2
    assert out["status"] == "partial" and out["sources"][0]["page"] == chunk["page"]


def test_retry_that_still_finds_nothing_keeps_not_in_docs():
    prov = RefusesWithCovering(retry_answers=False)
    out = Pipeline(prov).draft_answer("our database backup failed last night", "en",
                                      [next(c for c in Pipeline(FakeProvider()).kb.chunks)])
    assert prov.answer_calls == 2 and out["status"] == "not_in_docs"


def test_no_retry_when_nothing_covers_the_problem():
    class Nothing(FakeProvider):
        calls = 0

        def generate_json(self, system, user, schema):
            if "covering" in schema.get("properties", {}):
                Nothing.calls += 1
                return {"covering": [], "status": "not_in_docs", "answer": "Not covered.", "used_chunks": []}
            return super().generate_json(system, user, schema)
    p = Pipeline(Nothing())
    out = p.draft_answer("can the menus be in Hebrew", "en", [p.kb.chunks[0]])
    assert Nothing.calls == 1 and out["status"] == "not_in_docs"
