"""Model providers: Gemini (real) and Fake (tests, and the app when no key is set).

Gemini is called over its REST API with httpx (already a dependency), not the SDK:
two endpoints, no extra package, and easy to read in the presentation.

Env vars:
  GEMINI_API_KEY         required for the real model. Never in code or commits.
  GEMINI_MODEL           generation model, default gemini-3.5-flash-lite
  GEMINI_EMBED_MODEL     embedding model, default gemini-embedding-001
  GEMINI_FALLBACK_MODEL  used when the main model answers 503 (overloaded), default gemini-3.1-flash-lite.
                         Set it to "none" to turn the fallback off.
  EMBED_ITEMS_PER_MINUTE   texts embedded per minute, default 90. On the free tier every text in a batch
                           counts as one request toward the embedding model's per-minute limit.
  MAX_MODEL_CALLS_PER_DAY  safety cap on API calls per server per UTC day, default 400. The demo has no
                           sign-in, so without a cap anyone with the link could use up the key's quota.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from typing import Any, Protocol

import httpx

log = logging.getLogger("llm")

API = "https://generativelanguage.googleapis.com/v1beta"
EMBED_DIM = 768


class ModelError(RuntimeError):
    """The model could not answer (network, quota, bad output). The ticket stays unanalyzed."""


class ModelCapReached(ModelError):
    """This server's daily call cap (MAX_MODEL_CALLS_PER_DAY) is used up; calls work again the next UTC day."""


class Provider(Protocol):
    name: str
    real: bool

    def embed(self, texts: list[str], kind: str) -> list[list[float]]: ...
    def generate_json(self, system: str, user: str, schema: dict) -> dict: ...


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


class GeminiProvider:
    real = True

    def __init__(self, api_key: str, model: str | None = None, embed_model: str | None = None, timeout: float = 40.0):
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.embed_model = embed_model or os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
        self.name = f"{self.model} + {self.embed_model}"
        fb = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite").strip()
        self.fallback_model = "" if fb.lower() in ("", "none") or fb == self.model else fb
        self._client = httpx.Client(timeout=timeout, headers={"x-goog-api-key": api_key})
        # free tier: keep calls one at a time and spaced a little
        self._lock = threading.Lock()
        self._last = 0.0
        self.min_gap = float(os.getenv("GEMINI_MIN_GAP_SECONDS", "0.5"))
        self.max_per_day = int(os.getenv("MAX_MODEL_CALLS_PER_DAY", "400"))
        self._day, self._calls = "", 0
        self.embed_per_minute = int(os.getenv("EMBED_ITEMS_PER_MINUTE", "90"))
        self._embed_log: list[list] = []  # (time, items) of recent embedding calls
        self._embed_lock = threading.Lock()
        self._local = threading.local()  # which generation model answered last, per thread

    def _count_call(self) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        if day != self._day:
            self._day, self._calls = day, 0
        if self._calls >= self.max_per_day:
            raise ModelCapReached("daily model call cap reached (MAX_MODEL_CALLS_PER_DAY)")
        self._calls += 1

    def _post(self, path: str, body: dict, delays: tuple[int, ...] = (2, 5, 12, 25)) -> dict:
        for attempt in range(len(delays) + 1):
            with self._lock:
                self._count_call()
                wait = self.min_gap - (time.monotonic() - self._last)
                if wait > 0:
                    time.sleep(wait)
                try:
                    r = self._client.post(f"{API}/{path}", json=body)
                except httpx.HTTPError as e:
                    r, err = None, f"network error: {type(e).__name__}"
                self._last = time.monotonic()
            if r is not None and r.status_code == 200:
                return r.json()
            if r is not None:
                err = f"HTTP {r.status_code}: {_error_message(r)}"
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise ModelError(err)
            if attempt < len(delays):
                time.sleep(delays[attempt])
        raise ModelError(err)

    def reset_models_used(self) -> None:
        self._local.used = []

    def model_label(self) -> str:
        used = getattr(self._local, "used", None) or [self.model]
        return f"{' / '.join(dict.fromkeys(used))} + {self.embed_model}"

    def _embed_budget(self, n: int) -> list:
        """Wait until n more texts fit in the last 60 seconds' embedding budget."""
        n = min(n, self.embed_per_minute)
        with self._embed_lock:
            while True:
                now = time.monotonic()
                self._embed_log = [e for e in self._embed_log if now - e[0] < 60]
                used = sum(e[1] for e in self._embed_log)
                if used + n <= self.embed_per_minute:
                    entry = [now, n]
                    self._embed_log.append(entry)
                    return entry
                time.sleep(max(0.5, 60 - (now - min(e[0] for e in self._embed_log)) + 0.5))

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        # "similarity": ticket against ticket (app/similar.py), the same model in symmetric mode
        task = {"document": "RETRIEVAL_DOCUMENT", "similarity": "SEMANTIC_SIMILARITY"}.get(kind, "RETRIEVAL_QUERY")
        out: list[list[float]] = []
        step = max(1, min(50, self.embed_per_minute))
        for i in range(0, len(texts), step):
            batch = texts[i:i + step]
            entry = self._embed_budget(len(batch))
            body = {"requests": [{"model": f"models/{self.embed_model}", "content": {"parts": [{"text": t}]},
                                  "taskType": task, "outputDimensionality": EMBED_DIM} for t in batch]}
            data = self._post(f"models/{self.embed_model}:batchEmbedContents", body)
            entry[0] = time.monotonic()  # Google counts the batch when it arrives; measure from the answer
            embs = data.get("embeddings") or []
            if len(embs) != len(batch):
                raise ModelError("embedding count mismatch")
            # under 3072 dimensions gemini-embedding-001 vectors must be normalized by the caller
            out.extend(_normalize(e["values"]) for e in embs)
        return out

    def generate_json(self, system: str, user: str, schema: dict) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema},
        }
        # Google advises keeping Gemini 3 models at their default temperature, so it is only set when asked
        if os.getenv("GEMINI_TEMPERATURE"):
            body["generationConfig"]["temperature"] = float(os.environ["GEMINI_TEMPERATURE"])
        data, used = None, self.model
        try:
            # 503 means the model is overloaded on Google's side: two quick tries, then the fallback model
            retries = (3, 6) if self.fallback_model else (2, 5, 12, 25)
            data = self._post(f"models/{self.model}:generateContent", body, retries)
        except ModelError as e:
            if not self.fallback_model or not str(e).startswith(("HTTP 503", "HTTP 500", "HTTP 504")):
                raise
            log.warning("%s unavailable (%s), using %s", self.model, str(e)[:60], self.fallback_model)
            used = self.fallback_model
            data = self._post(f"models/{used}:generateContent", body)
        self._local.used = (getattr(self._local, "used", None) or []) + [used]
        try:
            cand = data["candidates"][0]
            parts = cand["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            if cand.get("finishReason") not in (None, "STOP"):
                # dev run 18: one reply came back cut mid-sentence as valid JSON; log why the model stopped
                log.warning("%s finished with %s", used, cand.get("finishReason"))
            return json.loads(text)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            reason = (data.get("candidates") or [{}])[0].get("finishReason") or data.get("promptFeedback", {})
            raise ModelError(f"unreadable model output ({type(e).__name__}, {reason})")


def _error_message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:200]
    except ValueError:
        return r.text[:200]


# ---------------------------------------------------------------- fake

_WORD = re.compile(r"[a-z0-9]+|[֐-׿]+")


class FakeProvider:
    """Deterministic stand-in. Embeddings are hashed bags of words; answers are templates.

    It tests the wiring (retrieval -> prompt -> parsing -> sources), not answer quality.
    """
    real = False
    name = "fake"

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * 64
            for w in _WORD.findall(t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1.0
            out.append(_normalize(v))
        return out

    def generate_json(self, system: str, user: str, schema: dict) -> dict:
        props = schema.get("properties", {})
        if "category" in props:
            m = re.search(r"<ticket>\n(.*)\n</ticket>", user, re.S)
            ticket = m.group(1) if m else user
            text = ticket.lower()
            clinical = any(w in text for w in ("סטנט", "stent", "treat", "לטפל"))
            return {"reason": "fake", "needs_medical_judgement": clinical,
                    "category": "clinical_question" if clinical else "other", "impact": "none",
                    "procedure_in_progress": False, "measurements_may_be_wrong": False, "likely_sections": [],
                    "search_query": re.sub(r"\s+", " ", ticket)[:200],
                    # complaint facts: always "nothing"; tests that need a flag use their own fake
                    "alleges_deficiency": False, "clinical_data_affected": False, "patient_impact": "none", "complaint_evidence": ""}
        if "groups" in props:  # knowledge gaps (app/gaps.py): a plain name per group
            return {"groups": [{"group": int(n), "topic": f"נושא {n}", "article_title": f"מאמר חסר {n}",
                                "questions": ["מה הבעיה?", "איך פותרים אותה?", "למי פונים?"], "mixed": False}
                               for n in re.findall(r'<group n="(\d+)"', user)]}
        if "reply" in props:  # reply template fitted to a ticket (app/reply_templates.py)
            m = re.search(r"<template>\n(.*)\n</template>", user, re.S)
            body = m.group(1) if m else ""
            refs = re.findall(r"^\[(c\d+)\]", user, re.M)
            steps = f"1. Fake step [{refs[0]}]" if refs else "[steps]"
            body = body.replace("{steps}", steps)
            body = re.sub(r"\{(requester|agent|version|ticket_id)\}", lambda x: f"<{x.group(1)}>", body)
            return {"reply": body, "used_chunks": refs[:1]}
        ids = re.findall(r"\[(c\d+)\]", user)
        if "passages" in props:  # second look: the fake finds nothing new
            return {"passages": [{"id": i, "helps": False, "part": ""} for i in ids]}
        if not ids:
            return {"status": "not_in_docs", "answer": "No relevant passage.", "used_chunks": []}
        return {"status": "answered",
                "answer": f"Fake answer based on [{ids[0]}].", "used_chunks": ids[:2]}


def get_provider() -> Provider | None:
    """The real model if a key is set, else None (the app then works without a model)."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if key:
        return GeminiProvider(key)
    if os.getenv("FAKE_MODEL") == "1":
        return FakeProvider()
    return None


def schema_obj(props: dict[str, Any], required: list[str]) -> dict:
    return {"type": "OBJECT", "properties": props, "required": required, "propertyOrdering": list(props)}
