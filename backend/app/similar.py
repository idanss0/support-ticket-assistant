"""Similar tickets (like ServiceNow's "similar incidents"): on a ticket, show earlier tickets about the same
problem and what was done in them.

What is compared: the English search query the classify step already wrote for every ticket. Hebrew and English
tickets about the same problem get close English queries, so a Hebrew ticket also finds an English one. Each
query is embedded once with gemini-embedding-001 in its SEMANTIC_SIMILARITY mode (ticket against ticket, not
question against passage) and kept in memory and in a small file under /tmp, keyed by the text, so an edit or a
re-analysis embeds again. No generation call is made.

Demo tickets (app/demo.py) are left out on both sides: their texts and answers are canned, so they would show
fixes that nobody wrote. See docs/wiki/decisions.md.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

from . import phi
from .llm import ModelError, Provider

log = logging.getLogger("similar")

CACHE_FILE = Path("/tmp/arteriq-kb-cache/ticket-vectors.json")
RETRY_AFTER = 90           # seconds to wait after an embedding quota error before trying again
MAX_SIMILAR = 3
SNIPPET = 420              # characters of the answer shown on the card
BEST_GAP = 0.05            # a match far below the best one is about something else, even above the floor


def min_score() -> float:
    """Cosine from which a ticket counts as similar. Set from the real tickets on dev (docs/wiki/evaluation.md):
    the same problem scored 0.897-1.0, another problem in the same category 0.81-0.888."""
    try:
        return float(os.getenv("SIMILAR_MIN_SCORE", "0.89"))
    except ValueError:
        return 0.89


def ticket_key_text(t) -> str:
    """What is embedded: the English search query, with the category; the ticket text when there is no query yet."""
    q = (t.search_query or "").strip()
    if q:
        return f"{t.category or 'other'}: {q}"
    return phi.masked(t.text.strip(), t.language)[:600]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class TicketVectors:
    """Embeddings of the real tickets' key texts, kept per ticket id with the hash of the text they came from."""

    def __init__(self, provider: Provider):
        self.provider = provider
        self._lock = threading.Lock()
        self._vecs: dict[str, tuple[str, np.ndarray]] = {}
        self._failed_at: Optional[float] = None
        self._load_cache()

    def _cache_id(self) -> str:
        return getattr(self.provider, "name", "provider")

    def _load_cache(self) -> None:
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data.get("provider") != self._cache_id():
            return
        for tid, (h, v) in data.get("vectors", {}).items():
            self._vecs[tid] = (h, np.asarray(v, dtype=np.float32))

    def _save_cache(self) -> None:
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            CACHE_FILE.write_text(json.dumps({"provider": self._cache_id(), "vectors": {
                tid: [h, [round(float(x), 6) for x in v]] for tid, (h, v) in self._vecs.items()}}), encoding="utf-8")
        except OSError:
            pass

    def ensure(self, tickets: Iterable, wait: bool = True) -> dict[str, np.ndarray]:
        """Vectors for these tickets, embedding only the ones that are new or changed (one batch call).
        After a quota error, returns what it already has and waits RETRY_AFTER seconds before trying again.
        wait=False (a page request): if another call is embedding now, for example the start-up warm-up, which
        can wait up to a minute for the embedding quota after the manuals are embedded, return the vectors
        already held instead of waiting, so the page does not time out."""
        tickets = [t for t in tickets if not t.demo]
        wanted = {t.id: _digest(ticket_key_text(t)) for t in tickets}
        if not self._lock.acquire(blocking=wait):
            return {tid: v for tid, (h, v) in list(self._vecs.items()) if wanted.get(tid) == h}
        try:
            todo = []
            for t in tickets:
                text = ticket_key_text(t)
                if not text:
                    continue
                h = _digest(text)
                have = self._vecs.get(t.id)
                if not have or have[0] != h:
                    todo.append((t.id, h, text))
            recent_fail = self._failed_at is not None and time.monotonic() - self._failed_at < RETRY_AFTER
            if todo and not recent_fail:
                try:
                    vecs = self.provider.embed([x[2] for x in todo], "similarity")
                    for (tid, h, _), v in zip(todo, vecs):
                        self._vecs[tid] = (h, np.asarray(v, dtype=np.float32))
                    self._failed_at = None
                    self._save_cache()
                    log.info("embedded %d ticket(s) for similar tickets", len(todo))
                except ModelError as e:
                    self._failed_at = time.monotonic()
                    log.warning("ticket embeddings unavailable: %s", e)
            return {tid: v for tid, (h, v) in self._vecs.items() if wanted.get(tid) == h}
        finally:
            self._lock.release()

    @property
    def busy(self) -> bool:
        """Another call is embedding tickets now (the start-up warm-up, or a new ticket's vector)."""
        return self._lock.locked()

    @property
    def unavailable(self) -> bool:
        return self._failed_at is not None and time.monotonic() - self._failed_at < RETRY_AFTER


def resolution_of(t) -> dict:
    """What the card shows as "what was done": the resolution the agent documented when closing the ticket; for a
    ticket closed before that was required, the answer that went out; else an answer an agent wrote, or the model's
    draft, labelled as a draft. Demo answers never get here (demo is excluded)."""
    documented = (t.resolution or "").strip() if t.status == "resolved" else ""
    text = documented or (t.answer or "").strip()
    if documented:
        kind = "documented"
    elif not text:
        kind = "none"
    elif t.status == "resolved":
        kind = "resolved"
    elif t.answer_by == "agent":
        kind = "agent"
    else:
        kind = "draft"
    snippet = text if len(text) <= SNIPPET else text[: SNIPPET - 1].rsplit(" ", 1)[0] + "…"
    out = {"kind": kind, "text": snippet}
    if documented:
        out["code"] = t.resolution_code
        out["by"] = t.resolved_by
    return out


def similar_to(t, tickets: list, vectors: Optional[TicketVectors], limit: int = MAX_SIMILAR) -> dict:
    """Up to `limit` real tickets most similar to t, with a score from 0 to 1 and what was done in them.
    reason explains an empty list: demo, not_analyzed, model_off, warming, unavailable, none."""
    if t.demo:
        return {"items": [], "reason": "demo", "min_score": min_score()}
    if vectors is None:
        return {"items": [], "reason": "model_off", "min_score": min_score()}
    if not (t.search_query or "").strip():
        return {"items": [], "reason": "not_analyzed", "min_score": min_score()}
    pool = [x for x in tickets if not x.demo]
    vecs = vectors.ensure(pool, wait=False)
    me = vecs.get(t.id)
    if me is None:
        return {"items": [], "reason": "warming" if vectors.busy else "unavailable", "min_score": min_score()}
    floor = min_score()
    scored = []
    for x in pool:
        if x.id == t.id or x.id not in vecs:
            continue
        s = float(vecs[x.id] @ me)
        if s >= floor:
            scored.append((s, x))
    # the most similar first; on a near tie (within 0.01) a resolved ticket goes first (one with a documented
    # resolution before one without), since its fix is known
    scored.sort(key=lambda sx: (-round(sx[0], 2), sx[1].status != "resolved", not sx[1].resolution_code, sx[1].id))
    if scored:
        best = max(sx[0] for sx in scored)
        scored = [sx for sx in scored if sx[0] >= best - BEST_GAP]
    items = [{
        "id": x.id, "subject": x.subject, "status": x.status, "category": x.category, "language": x.language,
        "answer_status": x.answer_status, "product_version": x.product_version, "created_at": x.created_at,
        "resolved_at": x.resolved_at, "score": round(s, 3), "resolution": resolution_of(x),
        "sources": [{"doc": s_.doc, "doc_id": s_.doc_id, "page": s_.page, "section": s_.section} for s_ in x.sources[:3]],
        "helpful": x.feedback.helpful,
    } for s, x in scored[:limit]]
    return {"items": items, "reason": "" if items else "none", "min_score": floor}
