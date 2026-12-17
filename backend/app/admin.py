"""Agents and system settings, edited in the admin screens (#/agents, #/settings).

Same pattern as the ticket store: every read comes from memory, every change is written through to Postgres
(tables agents and settings, backend/db/schema.sql) when DATABASE_URL is set. An empty table gets the
defaults below. Agents are never deleted, only deactivated, so their tickets and dashboard history stay.

The app has no login. Viewing is open; every change needs the admin code (env var ADMIN_KEY), see AdminGate.
"""
import hmac
import logging
import os
import threading
import time
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from . import sla
from .versions import DEFAULT_VERSIONS, MAX_VERSIONS, VERSION_RE, sort_versions
from .validate import clean_email

log = logging.getLogger("admin")

URGENCIES = ("critical", "high", "medium", "low")

# The fictional support team the app started with (tickets.py had them as a fixed list before Dec 17).
DEFAULT_AGENTS = [
    {"id": "dana", "name": "דנה כהן", "tier": 1, "email": "dana.cohen@arteriq-support.example", "active": True},
    {"id": "yossi", "name": "יוסי מזרחי", "tier": 1, "email": "yossi.mizrahi@arteriq-support.example", "active": True},
    {"id": "maya", "name": "מאיה פרידמן", "tier": 1, "email": "maya.friedman@arteriq-support.example", "active": True},
    {"id": "omer", "name": "עומר בן דוד", "tier": 2, "email": "omer.bendavid@arteriq-support.example", "active": True},
    {"id": "lior", "name": "ליאור אברהם", "tier": 2, "email": "lior.avraham@arteriq-support.example", "active": True},
]
MAX_AGENTS = 50
MIN_MINUTES, MAX_MINUTES = 5, 30 * 24 * 60  # SLA targets: 5 minutes to 30 days


class Agent(BaseModel):
    id: str
    name: str
    tier: Literal[1, 2]
    email: str = ""
    active: bool = True


class _AgentChecks(BaseModel):
    @field_validator("name", check_fields=False)
    @classmethod
    def _name(cls, v):
        if v is None:
            return v
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("name: at least 2 characters")
        return v

    @field_validator("email", check_fields=False)
    @classmethod
    def _email(cls, v):
        return None if v is None else clean_email(v)


class AgentIn(_AgentChecks):
    name: str = Field(min_length=2, max_length=60)
    tier: Literal[1, 2]
    email: str = Field(default="", max_length=254)


class AgentPatch(_AgentChecks):
    name: Optional[str] = Field(default=None, min_length=2, max_length=60)
    tier: Optional[Literal[1, 2]] = None
    email: Optional[str] = Field(default=None, max_length=254)
    active: Optional[bool] = None


class SlaTarget(BaseModel):
    response_min: int = Field(ge=MIN_MINUTES, le=MAX_MINUTES)
    resolution_min: int = Field(ge=MIN_MINUTES, le=MAX_MINUTES)

    @model_validator(mode="after")
    def _order(self):
        if self.response_min > self.resolution_min:
            raise ValueError("response target must not be longer than the resolution target")
        return self


class SettingsIn(BaseModel):
    """A change to the settings. Every part is optional; what is sent replaces that part."""
    sla: Optional[dict[Literal["critical", "high", "medium", "low"], SlaTarget]] = None
    # product versions a new ticket can pick from. Removing one keeps it on the tickets that already have it.
    versions: Optional[list[str]] = Field(default=None, min_length=1, max_length=MAX_VERSIONS)

    @field_validator("versions")
    @classmethod
    def _versions(cls, v):
        if v is None:
            return v
        v = [x.strip() for x in v]
        bad = [x for x in v if not VERSION_RE.match(x)]
        if bad:
            raise ValueError("versions: use numbers like 4.2.3")
        return sort_versions(v)

    @field_validator("sla")
    @classmethod
    def _all_urgencies(cls, v):
        if v is not None and set(v) != set(URGENCIES):
            raise ValueError("sla: give all four urgencies")
        return v


def _sla_out(targets: dict) -> dict:
    return {u: {"response_min": targets[u][0], "resolution_min": targets[u][1]} for u in URGENCIES}


class AdminStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._agents: dict[str, Agent] = {}
        self.db = None
        self.db_error = ""
        self.updated_at: Optional[str] = None
        self._reset_memory()

    def _reset_memory(self) -> None:
        self._agents = {a["id"]: Agent(**a) for a in DEFAULT_AGENTS}
        self._versions = list(DEFAULT_VERSIONS)
        sla.set_targets(sla.DEFAULT_TARGETS)

    # ---------- start ----------

    def load(self, db) -> None:
        """Agents and settings from the database; an empty table gets the defaults. Database unreachable
        (or tables missing): defaults in memory, error on /health."""
        self._reset_memory()
        self.db = db
        if db is None:
            return
        try:
            rows = db.load_agents()
            if rows:
                self._agents = {r["id"]: Agent(**{k: r[k] for k in Agent.model_fields}) for r in rows}
            else:
                db.upsert_agents([a.model_dump() for a in self._agents.values()])
                log.info("agents table was empty: saved the %d default agents", len(self._agents))
            settings = db.load_settings()
            if "sla" in settings:
                sla.set_targets({u: (v["response_min"], v["resolution_min"]) for u, v in settings["sla"].items()})
            else:
                db.put_setting("sla", _sla_out(sla.TARGETS))
            if settings.get("versions"):
                self._versions = sort_versions(settings["versions"])
            else:
                db.put_setting("versions", self._versions)
        except Exception as e:  # noqa: BLE001 - the app keeps running with the defaults
            log.error("agents / settings unreadable, using the defaults in memory: %s", _short(e))
            self.db, self.db_error = None, f"agents / settings unreadable on start: {_short(e)}"
            self._reset_memory()

    # ---------- agents ----------

    def agents(self) -> list[Agent]:
        return list(self._agents.values())

    def get(self, aid: str) -> Optional[Agent]:
        return self._agents.get(aid)

    def name(self, aid: str) -> Optional[str]:
        a = self._agents.get(aid)
        return a.name if a else None

    def active_ids(self) -> set[str]:
        return {a.id for a in self._agents.values() if a.active}

    def ids(self) -> set[str]:
        return set(self._agents)

    def add_agent(self, body: AgentIn) -> Agent:
        with self._lock:
            if len(self._agents) >= MAX_AGENTS:
                raise OverflowError("too many agents")
            n = len(self._agents) + 1
            while f"a{n:02d}" in self._agents:
                n += 1
            a = Agent(id=f"a{n:02d}", name=body.name, tier=body.tier, email=body.email, active=True)
            self._agents[a.id] = a
        self._write(lambda: self.db.upsert_agents([a.model_dump()]))
        return a

    def update_agent(self, aid: str, body: AgentPatch) -> Agent:
        with self._lock:
            a = self._agents.get(aid)
            if a is None:
                raise KeyError(aid)
            changes = body.model_dump(exclude_none=True)
            if changes.get("active") is False and a.active and len(self.active_ids()) <= 1:
                raise ValueError("at least one agent must stay active")
            new = a.model_copy(update=changes)
            self._agents[aid] = new
        self._write(lambda: self.db.upsert_agents([new.model_dump()]))
        return new

    # ---------- settings ----------

    def versions(self) -> list[str]:
        return list(self._versions)

    def settings(self) -> dict:
        return {"sla": _sla_out(sla.TARGETS), "versions": self.versions()}

    def update_settings(self, body: SettingsIn) -> dict:
        if body.sla is not None:
            sla.set_targets({u: (t.response_min, t.resolution_min) for u, t in body.sla.items()})
            self._write(lambda: self.db.put_setting("sla", _sla_out(sla.TARGETS)))
        if body.versions is not None:
            self._versions = list(body.versions)
            self._write(lambda: self.db.put_setting("versions", self._versions))
        return self.settings()

    def _write(self, fn) -> None:
        if self.db is None:
            return
        try:
            fn()
            self.db_error = ""
        except Exception as e:  # noqa: BLE001 - keep serving from memory, report on /health
            self.db_error = f"last write failed: {_short(e)}"
            log.error("admin write failed: %s", _short(e))


class AdminGate:
    """Checks the admin code (env var ADMIN_KEY) on every change in the admin screens.

    - ADMIN_KEY unset or shorter than 8 characters: every change is refused (503), so a fresh deployment
      is never open by mistake.
    - A wrong code counts against the caller; after MAX_FAILS wrong codes in WINDOW seconds the caller gets
      429 until the window passes, so the code cannot be guessed quickly.
    The code is compared in constant time and never logged.
    """
    MAX_FAILS = 5
    WINDOW = 600

    def __init__(self) -> None:
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def key() -> str:
        k = os.getenv("ADMIN_KEY", "").strip()
        return k if len(k) >= 8 else ""

    def check(self, given: str, client: str) -> str:
        """"" when the code is right, otherwise the refusal: "unset" | "locked" | "wrong"."""
        key = self.key()
        if not key:
            return "unset"
        t = time.monotonic()
        with self._lock:
            recent = [x for x in self._fails.get(client, []) if t - x < self.WINDOW]
            self._fails[client] = recent
            if len(recent) >= self.MAX_FAILS:
                return "locked"
            if given and hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8")):
                return ""
            recent.append(t)
            if len(self._fails) > 1000:  # keep the table small
                self._fails = {c: v for c, v in self._fails.items() if v and t - v[-1] < self.WINDOW}
            return "wrong"


def _short(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e).splitlines()[0][:200]}" if str(e) else type(e).__name__


registry = AdminStore()
gate = AdminGate()
