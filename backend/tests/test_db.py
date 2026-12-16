"""Database storage: data survives a "restart" (a new store loading from the same database).

The first two tests run only when TEST_DATABASE_URL points at a Postgres you can create schemas in, e.g.
  TEST_DATABASE_URL=postgresql://postgres@localhost:55432/postgres pytest tests/test_db.py
The test creates a throwaway schema and a role with the same rights the backend gets in Supabase
(read and write the three tables, row level security on), and drops both at the end.
"""
import os
import uuid
from pathlib import Path

import pytest

URL = os.getenv("TEST_DATABASE_URL")

SCHEMA_SQL = Path(__file__).parents[1] / "db" / "schema.sql"
SEEDS = Path(__file__).parents[1] / "app" / "kb" / "seed_tickets.json"


@pytest.fixture()
def app_url():
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    name = "t_" + uuid.uuid4().hex[:8]
    password = uuid.uuid4().hex
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(sql.SQL("create schema {}").format(sql.Identifier(name)))
        admin.execute(sql.SQL("set search_path to {}").format(sql.Identifier(name)))
        admin.execute(SCHEMA_SQL.read_text())
        admin.execute(sql.SQL("create role {} login password {}").format(sql.Identifier(name), sql.Literal(password)))
        admin.execute(sql.SQL("alter role {r} set search_path to {s}").format(r=sql.Identifier(name), s=sql.Identifier(name)))
        admin.execute(sql.SQL("grant usage on schema {s} to {r}").format(s=sql.Identifier(name), r=sql.Identifier(name)))
        admin.execute(sql.SQL("grant select, insert, update, delete on all tables in schema {s} to {r}")
                      .format(s=sql.Identifier(name), r=sql.Identifier(name)))
        admin.execute(sql.SQL("grant usage on all sequences in schema {s} to {r}")
                      .format(s=sql.Identifier(name), r=sql.Identifier(name)))
        for table in ("tickets", "feedback", "escalations"):
            admin.execute(sql.SQL("create policy backend_all on {s}.{t} for all to {r} using (true) with check (true)")
                          .format(s=sql.Identifier(name), t=sql.Identifier(table), r=sql.Identifier(name)))
    params = conninfo_to_dict(URL)
    params.update(user=name, password=password)
    yield make_conninfo(**params)
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(name)))
        admin.execute(sql.SQL("drop role {}").format(sql.Identifier(name)))


def _fresh_store(url):
    from app.db import Database
    from app.tickets import TicketStore
    store = TicketStore(Database(url))
    store.load(SEEDS)
    return store


def test_data_survives_restart(app_url):
    s1 = _fresh_store(app_url)
    assert s1.storage == "database"
    assert len(s1.list()) == 20  # empty database -> the 20 samples were saved

    t = s1.create("ArteriQ shows AQ-104 Association rejected", requester="Cath lab B", channel="email")
    assert t.id == "T21"
    t.category, t.urgency, t.answer, t.answer_by = "dicom_images", "high", "בדקו את ה-AE Title", "model"
    s1.touch(t, "analyzed", "סווג אוטומטית")
    s1.add_feedback(t, False, "חסר צעד", "התשובה המוצעת סומנה: לא עזרה")
    s1.add_feedback(t, True, "", "התשובה המוצעת סומנה: עזרה")
    s1.add_escalation(t, "bug_suspected", "קורה בכל חדר", "הועברה לדרג 2")
    assert s1.db_error == ""

    s2 = _fresh_store(app_url)  # the "restart"
    t2 = s2.get("T21")
    assert len(s2.list()) == 21
    assert t2.text == t.text and t2.requester == "Cath lab B" and t2.channel == "email"
    assert t2.category == "dicom_images" and t2.answer == "בדקו את ה-AE Title" and t2.answer_by == "model"
    assert t2.feedback.helpful is True  # the latest click wins
    assert t2.status == "escalated" and t2.escalation.reason == "bug_suspected" and t2.escalation.tier == 2
    assert [e.type for e in t2.events] == ["created", "analyzed", "feedback", "feedback", "escalated"]
    assert s2.create("second ticket after restart").id == "T22"  # numbering continues


def test_history_tables_keep_every_click(app_url):
    import psycopg
    s = _fresh_store(app_url)
    t = s.get("T01")
    s.add_feedback(t, True, "", "x")
    s.add_feedback(t, False, "", "x")
    s.add_escalation(t, "not_in_docs", "", "x")
    with psycopg.connect(app_url) as c:
        assert c.execute("select count(*) from feedback where ticket_id = 'T01'").fetchone()[0] == 2
        assert c.execute("select count(*) from escalations").fetchone()[0] == 1


def test_unreachable_database_falls_back_to_memory():
    from app.db import Database
    from app.tickets import TicketStore
    store = TicketStore(Database("postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=2"))
    store.load(SEEDS)
    assert store.storage == "memory" and "unreachable" in store.db_error
    assert len(store.list()) == 20
    assert "x@" not in store.db_error  # no credentials in the error text
