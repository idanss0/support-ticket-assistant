"""The documents added on Dec 17: the IT guide and knowledge articles (English, the AI answers from them) and
the Hebrew customer guides (never used for answers; offered to the customer when the answer cites a section
they cover)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.kb import get_kb, get_rag_kb, tokenize
from app.llm import FakeProvider
from app.rag import Pipeline

client = TestClient(main.app)
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
HEBREW_GUIDES = {"he_update", "he_license", "he_signin", "he_images", "he_disk"}


def test_ai_never_sees_the_hebrew_guides():
    rag_docs = {c["doc_id"] for c in get_rag_kb().chunks}
    assert rag_docs == {"guide", "release_notes", "it_guide", "articles"}
    assert {c["doc_id"] for c in Pipeline(FakeProvider()).kb.chunks} == rag_docs
    assert HEBREW_GUIDES <= {c["doc_id"] for c in get_kb().chunks}


def test_english_tokens_unchanged_and_hebrew_prefixes_removed():
    assert tokenize("Images do not reach ArteriQ, AQ-104") == ["imag", "reach", "arteriq", "aq-104", "aq", "104"]
    toks = tokenize("ובדיסקים")
    assert "דיסק" in toks and "בדיסקים" in toks and "ובדיסקים" in toks
    assert "את" not in tokenize("מחקו את הקבצים")


def test_search_filters_by_language_and_customer():
    kb = get_kb()
    he = kb.search("הדיסק מלא", 8, lang="he")["results"]
    assert he and all(r["language"] == "he" for r in he) and he[0]["doc_id"] == "he_disk"
    cust = kb.search("license expired", 8, customer_only=True)["results"]
    assert cust and all(r["customer_ok"] for r in cust)
    assert all(r["doc_id"] != "guide" for r in cust)  # the service guide holds engineer-only sections


def test_catalog_covers_point_to_real_sections_and_pdfs_ship():
    kb = get_kb()
    have = {(c["doc_id"], c["section"].split(" ")[0].rstrip(".")) for c in kb.chunks}
    for d in kb.docs:
        assert (FRONTEND / d["pdf"]).exists(), d["pdf"]
        for cov in d["covers"]:
            for n in cov["sections"]:
                assert (cov["doc_id"], n) in have, (d["id"], cov["doc_id"], n)
    assert {d["id"] for d in kb.docs if d["kind"] == "customer_guide"} == HEBREW_GUIDES


def test_hebrew_page_text_is_in_reading_order():
    p = client.get("/kb/pages/he_license/1").json()
    assert "הפעלה מקוונת" in p["text"] and p["pdf"].endswith(".pdf")


def test_customer_docs_follow_the_cited_sections():
    docs = main.customer_docs([{"doc_id": "guide", "section": "5.5 Request a license transfer", "page": 7}])
    assert [d["id"] for d in docs] == ["he_license"] and docs[0]["covers_cited"] == ["guide 5.5"]
    docs = main.customer_docs([{"doc_id": "release_notes", "section": "4. Upgrade notes", "page": 4}])
    assert [d["id"] for d in docs] == ["he_update"]
    assert main.customer_docs([{"doc_id": "guide", "section": "8.3 QCA", "page": 9}]) == []
    assert main.customer_docs([]) == []


def test_ticket_page_has_customer_docs():
    t = client.get("/tickets/T02").json()
    assert isinstance(t["customer_docs"], list)
    for r in t["related"]["results"]:
        assert r["language"] in ("en", "he") and "customer_ok" in r


def test_new_docs_are_in_the_table_of_contents_and_references_resolve():
    p = Pipeline(FakeProvider())
    assert "IT 3.1" in p.sections and "KA 1.2" in p.sections
    assert p.sections["IT 3.1"]["title"].startswith("IT guide: ")
    article = next(c for c in p.kb.chunks if c["doc_id"] == "articles" and c["section"].startswith("1.2"))
    got = {(c["doc_id"], c["section"].split(" ")[0]) for c in p.referenced_sections([article], limit=10)}
    assert ("guide", "4.2") in got and ("it_guide", "3.1") in got
    # the pointer in the text says the steps are given in the passage
    refs = {"c1": article, "c2": p.sections["IT 3.1"]["chunk"]}
    assert "(IT 3.1, given in passage [c2])" in p._link_references(article, refs)


def test_kb_search_hebrew_query_puts_hebrew_guides_first_in_hybrid(monkeypatch, tmp_path):
    monkeypatch.setattr("app.rag.CACHE_DIR", tmp_path)
    monkeypatch.setattr(main, "pipeline", Pipeline(FakeProvider()))
    c = TestClient(main.app)
    r = c.get("/kb/search", params={"q": "הדיסק מלא"}).json()
    assert r["mode"] == "hybrid" and r["results"][0]["doc_id"] == "he_disk"
    r = c.get("/kb/search", params={"q": "disk full AQ-901"}).json()
    assert all(x["language"] == "en" for x in r["results"])
    r = c.get("/kb/search", params={"q": "license", "customer": "true"}).json()
    assert r["results"] and all(x["customer_ok"] for x in r["results"])
