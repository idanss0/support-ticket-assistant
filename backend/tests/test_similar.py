"""Similar tickets (app/similar.py), with the fake model: hashed bag-of-words vectors, no network, no key.
The real model's scores are checked on dev (docs/wiki/evaluation.md); here we test the wiring and the rules."""
import pytest
from fastapi.testclient import TestClient

from app import main, similar
from app.llm import FakeProvider, ModelError
from app.rag import Pipeline
from app.similar import TicketVectors, resolution_of, similar_to, ticket_key_text
from app.tickets import TicketStore


class CountingFake(FakeProvider):
    def __init__(self):
        self.calls = []

    def embed(self, texts, kind):
        self.calls.append((len(texts), kind))
        return super().embed(texts, kind)


class Broken(FakeProvider):
    def embed(self, texts, kind):
        raise ModelError("HTTP 429: quota")


def _store(tmp_path):
    s = TicketStore(None)
    s.seed(main.Path(main.__file__).parent / "kb" / "seed_tickets.json")
    return s


def _analyzed(s, tid, query, category="dicom_images", **kw):
    t = s.get(tid)
    t.search_query, t.category = query, category
    for k, v in kw.items():
        setattr(t, k, v)
    return t


@pytest.fixture(autouse=True)
def cache_in_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(similar, "CACHE_FILE", tmp_path / "vectors.json")
    monkeypatch.setenv("SIMILAR_MIN_SCORE", "0.5")


def test_finds_the_same_problem_first_and_skips_itself(tmp_path):
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "PACS send fails association rejected AQ-104")
    _analyzed(s, "T02", "PACS send fails association rejected after update")
    _analyzed(s, "T03", "license expired QCA module unlicensed", category="licensing")
    out = similar_to(a, s.list(), TicketVectors(FakeProvider()))
    ids = [x["id"] for x in out["items"]]
    assert ids and ids[0] == "T02" and "T01" not in ids and "T03" not in ids
    assert 0.5 <= out["items"][0]["score"] <= 1


def test_demo_tickets_are_left_out_on_both_sides(tmp_path):
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "PACS send fails association rejected")
    d = _analyzed(s, "T02", "PACS send fails association rejected", demo=True)
    out = similar_to(a, s.list(), TicketVectors(FakeProvider()))
    assert "T02" not in [x["id"] for x in out["items"]]
    assert similar_to(d, s.list(), TicketVectors(FakeProvider()))["reason"] == "demo"


def test_vectors_are_embedded_once_in_one_batch_and_again_after_a_change(tmp_path):
    s = _store(tmp_path)
    for t in s.list():
        _analyzed(s, t.id, f"query about {t.id.lower()} pacs")
    p = CountingFake()
    v = TicketVectors(p)
    similar_to(s.get("T01"), s.list(), v)
    similar_to(s.get("T05"), s.list(), v)
    assert p.calls == [(len(s.list()), "similarity")]
    _analyzed(s, "T05", "a different query now")
    similar_to(s.get("T05"), s.list(), v)
    assert p.calls[-1] == (1, "similarity")


def test_cache_file_is_reused_by_a_new_server(tmp_path):
    s = _store(tmp_path)
    _analyzed(s, "T01", "pacs send fails")
    _analyzed(s, "T02", "pacs send fails again")
    TicketVectors(FakeProvider()).ensure(s.list())
    p = CountingFake()
    v = TicketVectors(p)
    v.ensure([s.get("T01"), s.get("T02")])
    assert p.calls == []


def test_quota_error_gives_an_empty_answer_not_a_crash(tmp_path):
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "pacs send fails")
    out = similar_to(a, s.list(), TicketVectors(Broken()))
    assert out == {"items": [], "reason": "unavailable", "min_score": 0.5}


def test_not_analyzed_and_model_off(tmp_path):
    s = _store(tmp_path)
    assert similar_to(s.get("T01"), s.list(), TicketVectors(FakeProvider()))["reason"] == "not_analyzed"
    assert similar_to(_analyzed(s, "T01", "x y"), s.list(), None)["reason"] == "model_off"


def test_below_the_floor_is_not_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMILAR_MIN_SCORE", "0.99")
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "pacs send fails association")
    _analyzed(s, "T02", "license expired module")
    out = similar_to(a, s.list(), TicketVectors(FakeProvider()))
    assert out["items"] == [] and out["reason"] == "none"


def test_resolution_labels(tmp_path):
    s = _store(tmp_path)
    t = s.get("T01")
    assert resolution_of(t)["kind"] == "none"
    t.answer, t.answer_by = "Steps from the guide", "model"
    assert resolution_of(t)["kind"] == "draft"
    t.answer_by = "agent"
    assert resolution_of(t)["kind"] == "agent"
    t.status = "resolved"
    assert resolution_of(t)["kind"] == "resolved"
    t.answer = "word " * 400
    r = resolution_of(t)["text"]
    assert len(r) <= similar.SNIPPET and r.endswith("…")


def test_key_text_uses_the_english_query_and_falls_back_to_the_text(tmp_path):
    s = _store(tmp_path)
    t = s.get("T01")
    assert ticket_key_text(t) == t.text.strip()[:600]
    t.search_query, t.category = "pacs send fails", "dicom_images"
    assert ticket_key_text(t) == "dicom_images: pacs send fails"


def test_endpoint(monkeypatch, tmp_path):
    monkeypatch.setattr("app.rag.CACHE_DIR", tmp_path)
    s = _store(tmp_path)
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "pipeline", Pipeline(FakeProvider()))
    monkeypatch.setattr(main, "ticket_vectors", TicketVectors(FakeProvider()))
    c = TestClient(main.app)
    c.get("/tickets/T01")  # analyzed on open (fake model)
    c.get("/tickets/T04")
    d = c.get("/tickets/T01/similar").json()
    assert set(d) == {"items", "reason", "min_score"}
    for x in d["items"]:
        assert x["id"] != "T01" and x["resolution"]["kind"] in ("resolved", "agent", "draft", "none")
    assert c.get("/tickets/NOPE/similar").status_code == 404


def test_endpoint_without_model(monkeypatch, tmp_path):
    s = _store(tmp_path)
    monkeypatch.setattr(main, "store", s)
    monkeypatch.setattr(main, "ticket_vectors", None)
    d = TestClient(main.app).get("/tickets/T01/similar").json()
    assert d["items"] == [] and d["reason"] in ("model_off", "not_analyzed")


def test_a_match_far_below_the_best_is_dropped(tmp_path, monkeypatch):
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "PACS send fails association rejected")
    _analyzed(s, "T02", "PACS send fails association rejected")
    _analyzed(s, "T03", "PACS send slow")
    monkeypatch.setenv("SIMILAR_MIN_SCORE", "0.1")
    v = TicketVectors(FakeProvider())
    vecs = v.ensure(s.list())
    far = float(vecs["T03"] @ vecs["T01"])
    assert far < 0.95  # T03 shares a word or two, T02 is the same text
    ids = [x["id"] for x in similar_to(a, s.list(), v)["items"]]
    assert ids[0] == "T02" and "T03" not in ids


def test_page_request_does_not_wait_for_the_warm_up(tmp_path):
    """Right after a restart the warm-up holds the lock while it waits for the embedding quota. A page request
    must answer at once ("warming") instead of waiting and timing out in the browser."""
    s = _store(tmp_path)
    a = _analyzed(s, "T01", "pacs send fails")
    _analyzed(s, "T02", "pacs send fails again")
    p = CountingFake()
    v = TicketVectors(p)
    v._lock.acquire()  # the warm-up is embedding
    try:
        assert v.busy
        out = similar_to(a, s.list(), v)
    finally:
        v._lock.release()
    assert out["reason"] == "warming" and out["items"] == []
    assert p.calls == []
    assert not v.busy
    out = similar_to(a, s.list(), v)  # once it is done, the same request embeds and answers
    assert out["reason"] == "" and out["items"][0]["id"] == "T02"
