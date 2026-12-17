"""Knowledge base search over the ArteriQ documents.

Keyword search (BM25) over chunks that scripts/build_kb.py makes. Two views of the same files:
- get_kb(): every document, English manuals and the Hebrew customer guides (the knowledge base screen).
- get_rag_kb(): only the documents the AI answers from (rag: true in data/manuals/catalog.json), the
  English source of truth. The Hebrew guides are never embedded, retrieved or quoted in an answer.
The English manuals are matched from a Hebrew query through a small hand-made glossary; Hebrew words
also match the Hebrew guides directly, with common one-letter prefixes (ו, ה, ב, ל, מ, ש, כ) removed.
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
HE_WORD = re.compile(r"[א-ת]+")
HE_PREFIX = set("והבלמשכ")
HE_STOP = set("""את של על עם זה זו לא אם או גם כי יש אין אני הוא היא הם מה כל אחרי לפני כמו רק עוד אז כן
אבל לנו לי לך שלנו שלי אצלנו בו בה בהם להם עד בין כך""".split())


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


def _he_forms(word: str) -> set[str]:
    """A Hebrew word and the same word without a one- or two-letter prefix ("ובדיסק" -> "בדיסק", "דיסק")
    and without a plural ending. Over-matching a little is fine for search; missing "לדיסק" is not."""
    forms = {word}
    if len(word) >= 4 and word[0] in HE_PREFIX:
        forms.add(word[1:])
        if len(word) >= 5 and word[1] in HE_PREFIX:
            forms.add(word[2:])
    for f in list(forms):
        if len(f) >= 5 and f[-2:] in ("ים", "ות"):
            forms.add(f[:-2])
    return {f for f in forms if f not in HE_STOP}


def tokenize(text: str) -> list[str]:
    out = []
    for t in TOKEN.findall(text.lower()):
        if t in STOP:
            continue
        out.append(_stem(t))
        if "-" in t:  # "aq-104" also matches "aq" + "104"
            out.extend(p for p in t.split("-") if p not in STOP)
    if HEB.search(text):  # English-only text tokenizes exactly as before
        for w in HE_WORD.findall(text):
            if len(w) >= 2 and w not in HE_STOP:
                out.extend(sorted(_he_forms(w)))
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
    def __init__(self, kb_dir: Path = KB_DIR, rag_only: bool = False):
        self.chunks = json.loads((kb_dir / "chunks.json").read_text(encoding="utf-8"))
        self.pages = json.loads((kb_dir / "pages.json").read_text(encoding="utf-8"))
        self.docs = json.loads((kb_dir / "docs.json").read_text(encoding="utf-8"))
        if rag_only:
            keep = {d["id"] for d in self.docs if d.get("rag", True)}
            self.chunks = [c for c in self.chunks if c["doc_id"] in keep]
            self.docs = [d for d in self.docs if d["id"] in keep]
        self._doc_by_id = {d["id"]: d for d in self.docs}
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

    def doc_ok(self, doc_id: str, lang: str = "", customer_only: bool = False) -> bool:
        d = self._doc_by_id.get(doc_id, {})
        return (not lang or d.get("language") == lang) and (not customer_only or bool(d.get("customer_ok")))

    def search(self, query: str, limit: int = 8, lang: str = "", customer_only: bool = False) -> dict:
        tokens, glossary_terms = expand_query(query)
        qcount = Counter(tokens)
        k1, b = 1.4, 0.75
        scored = []
        for i, tf in enumerate(self._docs_tokens):
            if (lang or customer_only) and not self.doc_ok(self.chunks[i]["doc_id"], lang, customer_only):
                continue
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
            results.append({**self.result_meta(c), "snippet": self._snippet(c["text"], set(qcount)),
                            "score": round(s / top, 3)})
        return {"query": query, "terms": sorted(set(tokens)), "glossary_terms": glossary_terms, "results": results}

    def result_meta(self, c: dict) -> dict:
        """The fields a search result shows: where the passage is, its language and whether it can be sent."""
        d = self._doc_by_id.get(c["doc_id"], {})
        return {"chunk_id": c["id"], "doc_id": c["doc_id"], "doc": c["doc"], "section": c["section"],
                "title": c["title"], "page": c["page"], "page_end": c["page_end"],
                "language": d.get("language", "en"), "customer_ok": bool(d.get("customer_ok"))}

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


@lru_cache
def get_rag_kb() -> KnowledgeBase:
    """Only what the AI answers from: the English documents."""
    return KnowledgeBase(rag_only=True)
