"""Postgres storage for tickets, feedback, escalations, agents and settings (Supabase in the cloud).

Used only when DATABASE_URL is set. Without it (local runs, tests) the ticket store stays in memory.
The schema is in backend/db/schema.sql. The connection uses the Supabase shared pooler (IPv4, session
mode), as a role that can only read and write these three tables in its own schema.
"""
import json
import logging
import threading
from datetime import datetime
from typing import Any, Callable, Optional

log = logging.getLogger("db")

TICKET_COLUMNS = ["id", "subject", "text", "language", "requester", "requester_phone", "requester_email",
                  "requester_site", "product_version", "channel", "opened_by", "assigned_to", "sample", "status", "category",
                  "urgency", "answer", "answer_by", "answer_status", "search_query", "classification_reason",
                  "escalation_suggested", "model", "model_connected", "analysis_error", "analyzed_at",
                  "sources", "retrieved", "events", "demo", "status_history", "first_response_at",
                  "resolved_at", "notes", "resolution", "resolution_code", "resolved_by", "attachments", "complaint_ai", "complaint_decisions",
                  "model_answer", "reply_outcome", "created_at", "updated_at"]
JSON_COLUMNS = {"sources", "retrieved", "events", "status_history", "notes", "attachments", "complaint_ai",
                "complaint_decisions", "reply_outcome"}

_UPSERT = (
    f"insert into tickets ({', '.join(TICKET_COLUMNS)}) values ({', '.join(['%s'] * len(TICKET_COLUMNS))}) "
    f"on conflict (id) do update set "
    + ", ".join(f"{c} = excluded.{c}" for c in TICKET_COLUMNS if c not in ("id", "created_at"))
)


class Database:
    """One connection, shared under a lock, reconnected once if it drops (the pooler closes idle ones)."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._conn = None
        self._lock = threading.Lock()

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        # prepare_threshold=None: no server-side prepared statements, so the pooler's transaction mode works too
        return psycopg.connect(self.url, autocommit=True, prepare_threshold=None, connect_timeout=10,
                               row_factory=dict_row, application_name="support-ticket-assistant")

    def run(self, fn: Callable[[Any], Any]) -> Any:
        import psycopg
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None or self._conn.closed:
                        self._conn = self._connect()
                    return fn(self._conn)
                except psycopg.OperationalError:
                    try:
                        if self._conn is not None:
                            self._conn.close()
                    finally:
                        self._conn = None
                    if attempt == 2:
                        raise
                    log.warning("database connection lost, reconnecting")

    # ---------- reads ----------

    def load_tickets(self) -> list[dict]:
        def q(conn):
            tickets = conn.execute("select * from tickets").fetchall()
            fb = conn.execute("select distinct on (ticket_id) ticket_id, helpful, comment from feedback "
                              "order by ticket_id, created_at desc, id desc").fetchall()
            esc = conn.execute("select distinct on (ticket_id) ticket_id, tier, reason, note, created_at from escalations "
                               "order by ticket_id, created_at desc, id desc").fetchall()
            return tickets, fb, esc

        tickets, fb, esc = self.run(q)
        fb_by = {r["ticket_id"]: {"helpful": r["helpful"], "comment": r["comment"]} for r in fb}
        esc_by = {r["ticket_id"]: {"tier": r["tier"], "reason": r["reason"], "note": r["note"], "at": r["created_at"]}
                  for r in esc}
        for t in tickets:
            t["feedback"] = fb_by.get(t["id"], {})
            t["escalation"] = esc_by.get(t["id"])
        return tickets

    def load_agents(self) -> list[dict]:
        return self.run(lambda c: c.execute("select id, name, tier, email, active from agents order by created_at, id").fetchall())

    def load_settings(self) -> dict:
        return {r["key"]: r["value"] for r in self.run(lambda c: c.execute("select key, value from settings").fetchall())}

    def schema_name(self) -> str:
        return self.run(lambda c: c.execute("select current_schema() as s").fetchone()["s"])

    def ping(self) -> None:
        """One small read in a read-only transaction. GET /health/db calls it, so a scheduled job can keep the
        free Supabase project from pausing (it pauses after a week with too few queries)."""
        def q(conn):
            with conn.transaction():
                conn.execute("set transaction read only")
                conn.execute("select 1 from tickets limit 1").fetchall()

        self.run(q)

    # ---------- writes ----------

    def upsert_tickets(self, rows: list[dict]) -> None:
        params = [[json.dumps(r[c], ensure_ascii=False, default=_json_default) if c in JSON_COLUMNS else r[c]
                   for c in TICKET_COLUMNS] for r in rows]

        def q(conn):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.executemany(_UPSERT, params)

        self.run(q)

    def insert_demo(self, rows: list[dict], feedback: list[tuple], escalations: list[tuple]) -> None:
        """The demo history in one transaction: tickets, then their feedback (ticket_id, helpful, at) and
        escalations (ticket_id, tier, reason, note, at)."""
        params = [[json.dumps(r[c], ensure_ascii=False, default=_json_default) if c in JSON_COLUMNS else r[c]
                   for c in TICKET_COLUMNS] for r in rows]

        def q(conn):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.executemany(_UPSERT, params)
                    cur.executemany("insert into feedback (ticket_id, helpful, comment, created_at) "
                                    "values (%s, %s, '', %s)", feedback)
                    cur.executemany("insert into escalations (ticket_id, tier, reason, note, created_at) "
                                    "values (%s, %s, %s, %s, %s)", escalations)

        self.run(q)

    def upsert_agents(self, rows: list[dict]) -> None:
        params = [(r["id"], r["name"], r["tier"], r["email"], r["active"]) for r in rows]

        def q(conn):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.executemany("insert into agents (id, name, tier, email, active) values (%s, %s, %s, %s, %s) "
                                    "on conflict (id) do update set name = excluded.name, tier = excluded.tier, "
                                    "email = excluded.email, active = excluded.active, updated_at = now()", params)

        self.run(q)

    def put_setting(self, key: str, value: Any) -> None:
        self.run(lambda c: c.execute("insert into settings (key, value) values (%s, %s) on conflict (key) do update "
                                     "set value = excluded.value, updated_at = now()",
                                     (key, json.dumps(value, ensure_ascii=False))))

    def add_feedback(self, ticket_row: dict, helpful: bool, comment: str) -> None:
        self._insert_with_ticket(ticket_row, "insert into feedback (ticket_id, helpful, comment) values (%s, %s, %s)",
                                 (ticket_row["id"], helpful, comment))

    def add_escalation(self, ticket_row: dict, tier: int, reason: str, note: str, at: datetime) -> None:
        self._insert_with_ticket(ticket_row, "insert into escalations (ticket_id, tier, reason, note, created_at) "
                                 "values (%s, %s, %s, %s, %s)", (ticket_row["id"], tier, reason, note, at))

    def add_attachment(self, ticket_row: dict, aid: str, name: str, mime: str, size: int, data: bytes) -> None:
        self._insert_with_ticket(ticket_row, "insert into attachments (id, ticket_id, name, mime, size, data) "
                                 "values (%s, %s, %s, %s, %s, %s)", (aid, ticket_row["id"], name, mime, size, data))

    def get_attachment(self, ticket_id: str, aid: str) -> Optional[bytes]:
        row = self.run(lambda c: c.execute("select data from attachments where id = %s and ticket_id = %s",
                                           (aid, ticket_id)).fetchone())
        return bytes(row["data"]) if row else None

    def delete_attachment(self, ticket_row: dict, aid: str) -> None:
        self._insert_with_ticket(ticket_row, "delete from attachments where id = %s and ticket_id = %s",
                                 (aid, ticket_row["id"]))

    def _insert_with_ticket(self, ticket_row: dict, sql: str, args: tuple) -> None:
        """The ticket row and the new feedback / escalation row are written in one transaction."""
        params = [json.dumps(ticket_row[c], ensure_ascii=False, default=_json_default) if c in JSON_COLUMNS
                  else ticket_row[c] for c in TICKET_COLUMNS]

        def q(conn):
            with conn.transaction():
                conn.execute(_UPSERT, params)
                conn.execute(sql, args)

        self.run(q)


def _json_default(o: Any) -> Any:
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(f"not JSON serializable: {type(o)}")


def open_database(url: Optional[str]) -> Optional[Database]:
    return Database(url) if url else None
