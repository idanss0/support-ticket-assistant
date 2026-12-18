"""GET /health/db: one real read for the keep-supabase-awake workflow, throttled, no error text out."""
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.db import Database

client = TestClient(main.app)


class FakeDb:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def ping(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("password authentication failed for user secret_user")


@pytest.fixture
def fake_db(monkeypatch):
    def use(db):
        monkeypatch.setattr(main, "_db", db)
        monkeypatch.setitem(main._db_ping, "at", None)
        monkeypatch.setitem(main._db_ping, "ok", False)
        return db
    return use


def test_no_database_configured():
    assert main._db is None  # the tests run without DATABASE_URL
    assert client.get("/health/db").json() == {"database": "none"}


def test_ok_and_throttled(fake_db):
    db = fake_db(FakeDb())
    assert client.get("/health/db").json() == {"database": "ok"}
    assert client.get("/health/db").json() == {"database": "ok"}
    assert db.calls == 1  # the second call inside a minute reuses the answer


def test_runs_again_after_a_minute(fake_db, monkeypatch):
    db = fake_db(FakeDb())
    client.get("/health/db")
    monkeypatch.setitem(main._db_ping, "at", main._db_ping["at"] - main.DB_PING_EVERY)
    client.get("/health/db")
    assert db.calls == 2


def test_error_hides_the_details(fake_db):
    fake_db(FakeDb(fail=True))
    r = client.get("/health/db")
    assert r.status_code == 200
    assert r.json() == {"database": "error"}
    assert "secret_user" not in r.text


def test_ping_is_a_read_only_select():
    executed = []

    class Conn:
        closed = False

        def transaction(self):
            class T:
                def __enter__(self_):
                    return self_

                def __exit__(self_, *a):
                    return False
            return T()

        def execute(self, sql, *a):
            executed.append(sql)

            class R:
                def fetchall(self_):
                    return []
            return R()

    db = Database("postgresql://unused")
    db._conn = Conn()
    db.ping()
    assert executed[0] == "set transaction read only"
    assert executed[1].lower().startswith("select")
