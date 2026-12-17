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
        for table in ("tickets", "feedback", "escalations", "agents", "settings"):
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


def test_requester_and_agents_survive_restart(app_url):
    s1 = _fresh_store(app_url)
    t = s1.create("AQ-505 on every report", requester="Tamar", channel="phone", requester_phone="04-000-2245",
                  requester_email="tamar@site.example", requester_site="Neve", opened_by="yossi", assigned_to="omer")
    s2 = _fresh_store(app_url)
    t2 = s2.get(t.id)
    assert (t2.requester_phone, t2.requester_email, t2.requester_site, t2.opened_by, t2.assigned_to) == \
        ("04-000-2245", "tamar@site.example", "Neve", "yossi", "omer")
    assert s2.get("T01").opened_by and s2.get("T01").requester  # samples were saved with their people


def test_old_sample_rows_get_backfilled(app_url):
    """A database filled before the requester and agent columns existed: the samples get their details on
    start, a ticket that isn't a sample is left alone, and the values are written back."""
    import psycopg
    _fresh_store(app_url)
    with psycopg.connect(app_url, autocommit=True) as c:
        c.execute("update tickets set requester = '', requester_phone = '', requester_email = '', "
                  "requester_site = '', opened_by = '', assigned_to = ''")
        c.execute("update tickets set requester = 'kept', requester_phone = '03-000-9999' where id = 'T02'")
        c.execute("insert into tickets (id, subject, text, language) values ('T21', 's', 'not a sample', 'en')")
    s = _fresh_store(app_url)
    assert all(s.get(f"T{i:02d}").opened_by for i in range(1, 21))
    assert s.get("T02").requester == "אבי טל"  # opened_by was empty, so the seed values win
    assert s.get("T21").opened_by == "" and s.get("T21").requester == ""
    with psycopg.connect(app_url) as c:
        assert c.execute("select count(*) from tickets where opened_by = ''").fetchone()[0] == 1  # only T21
    s.get("T05").requester = "edited later"
    s.save(s.get("T05"))
    assert _fresh_store(app_url).get("T05").requester == "edited later"  # a second start doesn't overwrite


def test_agents_and_settings_survive_restart(app_url):
    from app import sla
    from app.admin import AdminStore, AgentIn, AgentPatch, SettingsIn, SlaTarget
    from app.db import Database
    try:
        a1 = AdminStore()
        a1.load(Database(app_url))
        assert a1.db_error == "" and len(a1.agents()) == 5  # empty tables -> defaults saved
        new = a1.add_agent(AgentIn(name="רון לוי", tier=2, email="ron@arteriq-support.example"))
        a1.update_agent("maya", AgentPatch(active=False))
        a1.update_settings(SettingsIn(sla={u: SlaTarget(response_min=30, resolution_min=600)
                                           for u in ("critical", "high", "medium", "low")}))
        assert a1.db_error == ""

        sla.set_targets(sla.DEFAULT_TARGETS)
        a2 = AdminStore()  # the "restart"
        a2.load(Database(app_url))
        assert a2.get(new.id).name == "רון לוי" and a2.get(new.id).tier == 2
        assert a2.get("maya").active is False
        assert sla.TARGETS["low"] == (30, 600)
    finally:
        sla.set_targets(sla.DEFAULT_TARGETS)


def test_missing_admin_tables_fall_back_to_defaults(app_url):
    import psycopg
    from app import sla
    from app.admin import AdminStore
    from app.db import Database
    with psycopg.connect(URL, autocommit=True) as admin:
        schema = psycopg.conninfo.conninfo_to_dict(app_url)["user"]
        admin.execute(f'drop table "{schema}".settings')
    a = AdminStore()
    a.load(Database(app_url))
    assert a.db is None and "unreadable" in a.db_error
    assert len(a.agents()) == 5 and sla.TARGETS == sla.DEFAULT_TARGETS


def test_product_version_and_its_list_survive_restart(app_url):
    """The version column is saved; tickets saved without one (a database from before the field) get it once on
    start, and the versions setting is kept like the SLA targets."""
    import psycopg
    from app.admin import AdminStore, SettingsIn
    from app.db import Database
    s1 = _fresh_store(app_url)
    t = s1.create("AQ-104 after the upgrade", requester_site="Neve", product_version="4.2.2", opened_by="dana")
    with psycopg.connect(app_url, autocommit=True) as c:
        c.execute("update tickets set product_version = '' where sample")
    s2 = _fresh_store(app_url)
    assert s2.get(t.id).product_version == "4.2.2"
    assert s2.backfill_versions() == 19 and s2.get("T12").product_version == ""  # T12 runs 3.8
    with psycopg.connect(app_url) as c:
        assert c.execute("select count(*) from tickets where product_version = ''").fetchone()[0] == 1
    a1 = AdminStore()
    a1.load(Database(app_url))
    assert a1.versions() == ["4.1.2", "4.2.0", "4.2.1", "4.2.2", "4.2.3"]
    a1.update_settings(SettingsIn(versions=["4.2.3", "4.3.0"]))
    a2 = AdminStore()
    a2.load(Database(app_url))
    assert a2.versions() == ["4.2.3", "4.3.0"] and a2.db_error == ""
