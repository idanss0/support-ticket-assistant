"""Knowledge base search over the ArteriQ manuals.

For now this is keyword search (BM25) over chunks that scripts/build_kb.py makes.
The manuals are in English, so a Hebrew query is first mapped to English terms with a
small hand-made glossary. This is a stopgap: the RAG stage (Gemini embeddings + ChromaDB)
replaces it with semantic search that understands Hebrew directly.
"""
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

KB_DIR = Path(__file__).parent / "kb"

STOP = set("""a an the to of and or in on is it its for with from by at as be are was were this that these those
not no our we i my me you your can could does do did what when how why which who there their they them
has have had will would should after before about into than then so if but all any some one also just
still since last next week yesterday today""".split())

# Hebrew stem -> English terms used in the manuals. Matched as a substring of each Hebrew word.
GLOSSARY = {
    "קפא": "freeze freezes not responding", "קופא": "freeze freezes", "נתקע": "freeze freezes",
    "לא מגיב": "not responding freeze", "איטי": "slow", "מאט": "slow", "נסגר": "closes unexpectedly",
    "קורס": "closes unexpectedly crash", "קריס": "closes unexpectedly crash",
    "תמונ": "images image", "אנגיו": "angiography", "מגיע": "reach appear receive", "נקלט": "receive receiving images",
    "מתקבל": "receive", "דוח": "report reports", "רישיון": "license", "רשיון": "license",
    "לוח אם": "hardware id mismatch repair", "חומרה": "hardware", "החליפו": "hardware repair replaced",
    "סיסמ": "password forgotten", "נעול": "account locked", "ננעל": "account locked",
    "להיכנס": "sign-in sign", "כניסה": "sign-in", "התחבר": "sign-in", "משתמש": "user account",
    "הרשא": "permissions role", "מדיד": "measurement measurements qca", "מדידות": "measurements",
    "גדולות מדי": "measurements look wrong calibration", "שגוי": "wrong", "כיול": "calibration",
    "התקנ": "install installation", "עדכון": "update", "שדרוג": "upgrade update", "דיסק": "disk",
    "מקום": "disk space", "מלא": "full", "מודול": "module licensed", "מחיר": "account manager",
    "גרסה": "version", "גרסא": "version", "מטופל": "live procedure", "צנתור": "procedure cath lab",
    "גיבוי": "backup", "שגיאה": "error", "היצרות": "stenosis", "סטנט": "clinical physician",
    "אבחנ": "clinical physician", "טיפול": "clinical physician", "מנהל מערכת": "administrator",
    "שירות": "service", "רשת": "network", "חומת אש": "firewall", "פיירוול": "firewall",
    "מדפסת": "print report", "ייצוא": "export", "יצוא": "export", "תבנית": "template",
}

HEB = re.compile(r"[֐-׿]")
TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")


def _stem(t: str) -> str:
    """Very light English stemming, the same on both sides: closes/closing/closed -> clos."""
    if any(ch.isdigit() for ch in t):
        return t
    if len(t) > 5 and t.endswith("ing"):
        t = t[:-3]
    elif len(t) > 4 and t.endswith("ed"):
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    if len(t) > 4 and t.endswith("e"):
        t = t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        if t in STOP:
            continue
        out.append(_stem(t))
        if "-" in t:  # "aq-104" also matches "aq" + "104"
            out.extend(p for p in t.split("-") if p not in STOP)
    return out


def expand_query(q: str) -> tuple[list[str], list[str]]:
    """Return (search tokens, english terms that came from the Hebrew glossary)."""
    terms = []
    if HEB.search(q):
        for stem, eng in GLOSSARY.items():
            if stem in q:
                terms.extend(eng.split())
    return tokenize(q) + tokenize(" ".join(terms)), terms


class KnowledgeBase:
    def __init__(self, kb_dir: Path = KB_DIR):
        self.chunks = json.loads((kb_dir / "chunks.json").read_text(encoding="utf-8"))
        self.pages = json.loads((kb_dir / "pages.json").read_text(encoding="utf-8"))
        self.docs = json.loads((kb_dir / "docs.json").read_text(encoding="utf-8"))
        self._docs_tokens = []
        for c in self.chunks:
            # title counts twice: a hit in the title says more than a hit in the body
            toks = tokenize(c["title"]) * 2 + tokenize(c["section"]) + tokenize(c["text"])
            self._docs_tokens.append(Counter(toks))
        self._len = [sum(t.values()) for t in self._docs_tokens]
        self._avg = sum(self._len) / max(len(self._len), 1)
        df = Counter()
        for t in self._docs_tokens:
            df.update(t.keys())
        n = len(self.chunks)
        self._idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def search(self, query: str, limit: int = 8) -> dict:
        tokens, glossary_terms = expand_query(query)
        qcount = Counter(tokens)
        k1, b = 1.4, 0.75
        scored = []
        for i, tf in enumerate(self._docs_tokens):
            s = 0.0
            for w in qcount:
                f = tf.get(w)
                if f:
                    s += self._idf[w] * f * (k1 + 1) / (f + k1 * (1 - b + b * self._len[i] / self._avg))
            if s > 0:
                scored.append((s, i))
        scored.sort(reverse=True)
        top = scored[0][0] if scored else 1.0
        results = []
        for s, i in scored[:limit]:
            c = self.chunks[i]
            results.append({
                "chunk_id": c["id"], "doc_id": c["doc_id"], "doc": c["doc"], "section": c["section"],
                "title": c["title"], "page": c["page"], "page_end": c["page_end"],
                "snippet": self._snippet(c["text"], set(qcount)), "score": round(s / top, 3),
            })
        return {"query": query, "terms": sorted(set(tokens)), "glossary_terms": glossary_terms, "results": results}

    @staticmethod
    def _snippet(text: str, qtokens: set[str], width: int = 260) -> str:
        if len(text) <= width:
            return text
        parts = [p for p in re.split(r"(?<=[.!?])\s+|\n", text) if p.strip()]
        best = max(parts, key=lambda p: len(set(tokenize(p)) & qtokens), default=text)
        if len(best) <= width:
            return best
        return best[: width - 1].rsplit(" ", 1)[0] + "…"

    def page(self, doc_id: str, page: int) -> str | None:
        pages = self.pages.get(doc_id)
        if not pages or not 1 <= page <= len(pages):
            return None
        return pages[page - 1]


@lru_cache
def get_kb() -> KnowledgeBase:
    return KnowledgeBase()
