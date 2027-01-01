"""Patient identifiers are masked before any ticket text goes to the model (Gemini).

Why: the app uses Gemini's free tier, and its terms say Google may use what is sent to improve its products,
human reviewers may read it, and personal information should not be sent at all. A support ticket from a cath
lab can carry a patient's name, ID number, date of birth or record number. Those are not needed to fix the
software, so they are replaced with tags before a prompt or an embedding is made.

How: fixed patterns in code, never a model (sending the text to a model to find the identifiers is exactly
what this module prevents, and local name-finding models for Hebrew are too heavy for the free server).
Each value gets a numbered tag in the ticket's language ("[ת״ז 1]", "[NAME 1]"), the same value the same tag,
so the model can still tell that two records belong to one patient.

What is masked:
- Israeli ID numbers: 9 digits with a valid check digit anywhere (also written 12345678-2), and after an ID word
  (ת"ז, ID number) 5-9 digits, or 9 digits split by spaces or hyphens (039-337-423, "ID 123-45-6782").
- Record numbers (MRN, accession, patient ID, מספר תיק) after their word, and DICOM's PatientID.
- Dates of birth only next to a birth word (נולד, ת. לידה, DOB, born) and DICOM's PatientBirthDate.
- Names only after a name word: "שם המטופל", "בשם", "מר", "גב'", "Patient name", "Patient:", "Mr.", "patient John
  Smith", "המטופל דוד כהן," and DICOM's DOE^JOHN form and PatientName. English name words are matched in any
  case ("PATIENT NAME: JOHN SMITH", "mr. avi cohen"); names may carry accents or inner capitals (José, McDonald,
  O'Brien). Direction marks (U+200E/F and the embedding/isolate marks) and Hebrew vowel points never end a match.
- Phone numbers and email addresses written in the text.
- DICOM UIDs (study, series, image), except the standard's own UIDs (1.2.840.10008.*), which name a format.

Left alone on purpose, because the fix needs them: error codes (AQ-203), versions (4.2.1), server IP addresses,
procedure dates, product and menu names.

Known limits: a name with no name word before it is not found (many Hebrew names are also ordinary words);
a date of birth with no birth word is not found; patterns are not a guarantee. The original text is still
stored in the database: this protects what leaves for the model, it does not anonymize the database.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("name", "id", "mrn", "dob", "phone", "email", "uid")
TAGS = {
    "he": {"name": "שם", "id": "ת״ז", "mrn": "מספר תיק", "dob": "תאריך לידה", "phone": "טלפון", "email": "מייל",
           "uid": "מזהה בדיקה"},
    "en": {"name": "NAME", "id": "ID", "mrn": "MRN", "dob": "DOB", "phone": "PHONE", "email": "EMAIL",
           "uid": "STUDY UID"},
}
LABELS_HE = {"name": "שם", "id": "תעודת זהות", "mrn": "מספר תיק או רשומה", "dob": "תאריך לידה", "phone": "טלפון",
             "email": "כתובת מייל", "uid": "מזהה בדיקה (UID)"}

_HEB = re.compile(r"[\u0590-\u05FF]")
_BIDI = "\u200e\u200f\u202a-\u202e\u2066-\u2069"      # direction marks: invisible, so they never end a match
_NIQQUD = "\u0591-\u05c7"                                 # Hebrew vowel points and cantillation
_S = rf"[\s{_BIDI}]"                                       # a space or a direction mark
_H = rf"[ \t{_BIDI}]"                                      # the same, without a line break
_HW = rf"[\u05D0-\u05EA][\u05D0-\u05EA{_NIQQUD}{_BIDI}'\"׳״-]*"   # one Hebrew word
_LAT = "A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F"      # Latin letters, accented ones too
_EW = rf"[{_LAT}](?:[{_LAT}\u0300-\u036F{_BIDI}]|['’\-](?=[{_LAT}]))*(?![\w'’\-])"   # one English word
_EN_NAME = rf"{_EW}(?:,?{_H}+{_EW}){{0,2}}"                 # up to 3 words, "Smith, John" too
_GERESH = "['׳]"
_QUOTE = "[\"״]"

# -- ID numbers
_ID_CUE = (rf"(?:ת{_QUOTE}?\.?ז\.?|ת\.ז\.?|תעודת\s+זהות|מספר\s+זהות|מס{_GERESH}?\s*זהות|"
           r"(?:national\s+)?ID\s*(?:number|no\.?|#)|identity\s+(?:number|card)|teudat\s+zehut)")
# 9 digits split by spaces or hyphens ("039-337-423", "12345678-2") or 5-9 digits in one run
_ID_AFTER_CUE = re.compile(rf"(?:{_ID_CUE}|\bID\b(?={_S}*[:#]?{_S}*\d(?:[\- ]?\d){{8}}(?!\d))){_S}*[:#.\-]?{_S}*"
                           r"(\d(?:[\- ]?\d){8}|\d{5,9})(?!\d)", re.I)
_NINE = re.compile(r"(?<![\w.\-/])(\d{9}|\d{8}-\d)(?![\w\-/]|\.\d)")

# -- record numbers
_MRN_CUE = (rf"(?:MRN|medical\s+record\s*(?:number|no\.?|#)?|patient\s*(?:id|number|no\.?|#)|accession\s*"
            rf"(?:number|no\.?|#)?|hospital\s+number|\(0010,\s*0020\)\s*(?:PatientID|Patient\s+ID)?|PatientID|"
            rf"מספר\s+(?:תיק|מטופל|רשומה|אקסשן|accession)|מס{_GERESH}?\s*(?:תיק|מטופל|רשומה))")
_MRN = re.compile(rf"{_MRN_CUE}{_S}*[:#=]?{_S}*(?:is\s+|הוא\s+)?([A-Z0-9][A-Z0-9\-/]{{2,24}})(?![\w])", re.I)

# -- dates of birth
_DATE = (r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|\d{8}|"
         r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?,?\s+\d{4}|"
         r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|(?:19|20)\d{2})")
_DOB_CUE = (rf"(?:נולד(?:ה)?(?:\s+ב-?)?|ילי(?:ד|דת)|ת{_QUOTE}?\.?\s?לידה|תאריך\s+(?:ה)?לידה|"
            r"DOB|D\.O\.B\.?|date\s+of\s+birth|birth\s*date|born(?:\s+on|\s+in)?|\(0010,\s*0030\)\s*(?:PatientBirthDate|Patient's\s+Birth\s+Date)?|PatientBirthDate)")
_DOB = re.compile(rf"{_DOB_CUE}{_S}*[:=]?{_S}*({_DATE})(?!\d)", re.I)

# -- names
_STOP_HE = {"על", "של", "עם", "לא", "כבר", "הזה", "הזאת", "זה", "זו", "שלנו", "שלו", "שלה", "היה", "הייתה", "היתה",
            "קיבל", "קיבלה", "נמצא", "נמצאת", "שוכב", "שוכבת", "מחכה", "בחדר", "בצנתור", "בבדיקה", "אחר", "אחרת",
            "הבא", "הבאה", "הראשון", "השני", "דחוף", "דחופה", "חדש", "חדשה", "את", "גם", "רק", "עוד", "כמו", "אצלנו",
            "בלי", "יש", "אין", "הגיע", "הגיעה", "נרשם", "נרשמה", "עבר", "עברה", "אותו", "אותה", "ב", "ל", "ו",
            "מהבוקר", "אתמול", "היום", "שלי", "שהגיע", "שהגיעה", "שנרשם", "שנרשמה", "ועכשיו", "אבל", "כי", "אם",
            "ביקש", "ביקשה", "התקשר", "התקשרה", "אמר", "אמרה", "כתב", "כתבה", "פנה", "פנתה", "שאל", "שאלה", "צריך",
            "צריכה", "רוצה", "מבקש", "מבקשת", "טוען", "טוענת", "דיווח", "דיווחה", "נפגע", "נפגעה", "הועבר", "הועברה",
            "או", "האמיתי", "האמיתית", "המלא", "הנכון", "הנכונה", "השגוי", "השגויה", "הקודם", "הקודמת", "בעברית",
            "באנגלית", "מופיע", "מופיעה", "שגוי", "שגויה", "ריק", "ריקה", "חסר", "חסרה", "בדוח", "במערכת", "בארטריק"}
_STOP_EN = {w.lower() for w in (
    "Study", "Studies", "Images", "Image", "Worklist", "Record", "Records", "Data", "Report", "Reports", "Is", "Was",
    "The", "A", "An", "On", "In", "With", "Name", "List", "Id", "Table", "Has", "Had",
    # after a case-insensitive cue a name may be lower case or capitals, so ordinary words have to end it
    "are", "were", "be", "been", "have", "and", "or", "but", "to", "from", "for", "of", "by", "at", "as", "not", "no",
    "yes", "who", "which", "that", "this", "these", "his", "her", "their", "its", "he", "she", "they", "we", "it",
    "called", "calls", "said", "says", "came", "arrived", "reported", "reports", "asked", "asks", "wants", "needs",
    "did", "does", "do", "can", "could", "would", "should", "must", "when", "while", "after", "before", "since",
    "today", "yesterday", "tomorrow", "again", "also", "still", "now", "then", "there", "here", "field", "shows",
    "showed", "shown", "appears", "missing", "wrong", "empty", "blank", "changed", "unknown", "none", "anonymous",
    "test", "demo", "male", "female", "man", "woman", "adult", "child", "infant", "stable", "dob", "mrn", "ok",
    "error", "arteriq", "pacs", "dicom", "hl7", "ris", "ct", "mri", "cath", "lab", "dr", "mr", "mrs", "ms")}
_NOT_IN_WORD = rf"(?<![\u05D0-\u05EA{_NIQQUD}])"
_NAME_FIELD_HE = re.compile(   # "שם המטופל: אבי בן דוד" - a labelled field, up to 3 words
    rf"{_NOT_IN_WORD}שם{_S}+(?:ה)?(?:מטופל(?:ת)?|חולה|פציינט(?:ית)?){_S}*[:\-]?{_S}*({_HW}(?:{_S}+{_HW}){{0,2}})")
_NAME_STRONG_HE = re.compile(  # "בשם דוד כהן", "גב' לוי", "מר כהן" - up to 2 words
    rf"{_NOT_IN_WORD}(?:בשם|ה?גב{_GERESH}|גברת|מר){_S}*[:\-]?{_S}+({_HW}(?:{_S}+{_HW})?)")
_NAME_WEAK_HE = re.compile(
    rf"{_NOT_IN_WORD}[ושלב]?(?:ה?מטופל(?:ת)?|ה?חולה|ה?פציינט(?:ית)?){_S}*[:\-]?{_S}+({_HW}(?:{_S}+{_HW})?)"
    rf"(?={_S}*(?:,|\(|–|-\s|ת{_QUOTE}|בן\s|בת\s|יליד|נולד|מספר|מס{_GERESH}|$))")
# English cues are matched in any case ("PATIENT NAME:", "mr."); the name itself is checked in _trim_en
_SEP_EN = rf"{_S}*(?P<sep>[:=\-–])?{_S}*"
_DICOM_NAME = r"[A-Z][A-Za-z'\-]*\^[A-Za-z'\-^]+"
_NAME_EN_FIELD = re.compile(   # "Patient name: John Smith", "patient's name = ...", "Pt name - ..."
    rf"(?i:patient(?:['’]s)?\s+name|\bpt\.?\s+name|name\s+of\s+the\s+patient){_SEP_EN}(?P<name>{_EN_NAME}|{_DICOM_NAME})")
_NAME_EN_TITLE = re.compile(   # "Mr. Cohen", "MR. COHEN", "mr. avi cohen"; without the dot only "Mr Cohen"
    rf"(?<![\w.])(?<!\d\s)(?:(?P<dot>(?i:mr|mrs)\.|[Mm]s\.)|(?:Mr|Mrs|Ms|Miss)\b){_SEP_EN}(?P<name>{_EN_NAME}|{_DICOM_NAME})")
_NAME_EN_OTHER = re.compile(   # DICOM's PatientName and "named Smith"
    rf"(?:(?P<dicom>\(0010,\s*0010\)\s*(?:PatientName|Patient's\s+Name)?|PatientName)|\b(?i:named)){_SEP_EN}"
    rf"(?P<name>{_EN_NAME}|{_DICOM_NAME})")
_NAME_EN_LABEL = re.compile(   # "Patient: John Smith", "patient: Smith, John", "Patient - John Smith"
    rf"\b(?P<cue>(?i:patient)){_H}*(?:[:=]|{_H}[\-–]){_S}*(?P<name>{_EN_NAME})")
_NAME_PATIENT_EN = re.compile(rf"\b(?i:patient){_S}+(?P<name>{_EN_NAME})")   # "patient John Smith": 2+ words
_EW_RX = re.compile(_EW)
_NAME_DICOM = re.compile(r"\b([A-Z][A-Za-z'\-]+\^[A-Z][A-Za-z'\-]+(?:\^[A-Za-z'\-]*)*)")

# -- contact details and UIDs
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(
    r"(?<![\w.])(?:\+972[\s\-]?|0)(?:[2-489]|5\d|7\d)[\s\-]?\d{3}[\s\-]?\d{4}(?![\w])"
    r"|(?<![\w.])(?:\+1[\s\-.]?)?\(?\d{3}\)?[\s\-.]\d{3}[\s\-.]\d{4}(?![\w])"
    r"|(?<![\w.])\+\d{1,3}[\s\-]?\d[\d\s\-]{6,13}\d(?![\w])")
_UID = re.compile(r"(?<![\w.])(\d+(?:\.\d+){5,})(?![\w.])")
_STANDARD_UID = "1.2.840.10008."


@dataclass
class Hit:
    kind: str
    start: int
    end: int
    value: str


def id_checksum_ok(digits: str) -> bool:
    """The Israeli ID check digit: weights 1,2,1,2,... over 9 digits, digits of each product summed, total % 10 == 0."""
    d = digits.zfill(9)
    if len(d) != 9 or not d.isdigit() or d == "000000000":
        return False
    total = 0
    for i, ch in enumerate(d):
        n = int(ch) * (1 if i % 2 == 0 else 2)
        total += n if n < 10 else n - 9
    return total % 10 == 0


def _plain(word: str) -> str:
    """A word as the stop lists spell it: no quote marks, vowel points or direction marks."""
    return re.sub(rf"[{_NIQQUD}{_BIDI}]", "", word).strip("'\"׳״-")


def _words_ok_he(words: str) -> bool:
    parts = words.split()
    return bool(parts) and not any(_plain(w) in _STOP_HE for w in parts)


def _trim_he(words: str) -> str:
    """A name after a strong word ends at the first stop word ("בשם דוד כהן הגיע" -> "דוד כהן").
    Returns the start of the original text, so spacing and marks inside the name stay as written."""
    end = 0
    for m in re.finditer(r"\S+", words):
        if _plain(m.group()) in _STOP_HE or not _plain(m.group()):
            break
        end = m.end()
    return words[:end]


def _trim_en(words: str, lower_ok: bool = False, caps_ok: bool = False) -> str:
    """The start of `words` that reads as a name: capitalized words (McDonald, O'Brien, José); all-capital words
    only when caps_ok; an all-lower-case name ("avi cohen") only when lower_ok. Ends at a stop word."""
    end, last = 0, None
    for m in _EW_RX.finditer(words):
        w = re.sub(rf"[{_BIDI}]", "", m.group())
        if w.lower() in _STOP_EN:
            break
        if w[0].islower():
            kind = "lower"
        elif any(c.islower() for c in w):
            kind = "cap"
        else:
            kind = "caps" if len(w) > 1 else "initial"
        comma = "," in words[end:m.start()]
        if kind == "initial" or (kind == "caps" and not caps_ok):
            break
        if kind == "lower" and not (lower_ok and last in (None, "lower") and not comma):
            break                                   # "avi cohen" and "avi Cohen", never "Cohen called"
        last = kind
        end = m.end()
    return words[:end]


def find(text: str) -> list[Hit]:
    """Every identifier found, in text order, without overlaps (the earlier and then the longer one wins)."""
    hits: list[Hit] = []

    def add(kind: str, m: re.Match, group: int | str = 0, value: str | None = None) -> None:
        v = value if value is not None else m.group(group)
        if not v:
            return
        start = m.start(group) if value is None else m.start(group) + m.group(group).find(v)
        hits.append(Hit(kind, start, start + len(v), v))

    for m in _EMAIL.finditer(text):
        add("email", m)
    for m in _UID.finditer(text):
        if not m.group(1).startswith(_STANDARD_UID):
            add("uid", m, 1)
    for m in _ID_AFTER_CUE.finditer(text):
        add("id", m, 1)
    for m in _NINE.finditer(text):
        if id_checksum_ok(m.group(1).replace("-", "")):
            add("id", m, 1)
    for m in _MRN.finditer(text):
        if re.search(r"\d", m.group(1)):
            add("mrn", m, 1)
    for m in _DOB.finditer(text):
        add("dob", m, 1)
    for m in _PHONE.finditer(text):
        add("phone", m)
    for m in _NAME_DICOM.finditer(text):
        add("name", m, 1)
    for m in [*_NAME_FIELD_HE.finditer(text), *_NAME_STRONG_HE.finditer(text)]:
        name = _trim_he(m.group(1))
        if name:
            add("name", m, 1, name)
    for m in _NAME_WEAK_HE.finditer(text):
        if _words_ok_he(m.group(1)):
            add("name", m, 1)
    for rx in (_NAME_EN_FIELD, _NAME_EN_TITLE, _NAME_EN_OTHER, _NAME_EN_LABEL):
        for m in rx.finditer(text):
            g = m.groupdict()
            if "^" in g["name"]:
                name = g["name"]
            elif rx is _NAME_EN_FIELD:
                name = _trim_en(g["name"], lower_ok=bool(g["sep"]), caps_ok=True)
            elif rx is _NAME_EN_TITLE:
                name = _trim_en(g["name"], lower_ok=bool(g["dot"]), caps_ok=bool(g["dot"]))
            elif rx is _NAME_EN_OTHER:
                name = _trim_en(g["name"], caps_ok=bool(g["dicom"]))
            else:
                name = _trim_en(g["name"], caps_ok=g["cue"].isupper())
            if name:
                add("name", m, "name", name)
    for m in _NAME_PATIENT_EN.finditer(text):
        name = _trim_en(m.group("name"))
        if len(_EW_RX.findall(name)) >= 2:
            add("name", m, "name", name)

    hits.sort(key=lambda h: (h.start, -(h.end - h.start)))
    out: list[Hit] = []
    for h in hits:
        if out and h.start < out[-1].end:
            continue
        out.append(h)
    return out


def language_of(text: str) -> str:
    heb = len(_HEB.findall(text))
    lat = len(re.findall(r"[A-Za-z]", text))
    return "he" if heb and heb >= lat * 0.25 else "en"


def _key(kind: str, value: str) -> str:
    v = re.sub(rf"[{_BIDI}]", "", value).strip().lower()
    if kind in ("id", "phone"):
        v = re.sub(r"\D", "", v).lstrip("0")
    elif kind == "name":
        v = re.sub(r"[\s^,]+", " ", v).strip()
    return v


def mask(text: str, language: str | None = None) -> tuple[str, list[dict]]:
    """(text with every identifier replaced by its tag, [{"kind", "count"}] in KINDS order).
    The same value gets the same tag ("[ת״ז 1]" twice), so the model still sees that two mentions match."""
    if not text:
        return text or "", []
    hits = find(text)
    if not hits:
        return text, []
    tags = TAGS.get(language or language_of(text), TAGS["en"])
    numbers: dict[tuple[str, str], int] = {}
    per_kind: dict[str, int] = {}
    parts, last = [], 0
    for h in hits:
        k = (h.kind, _key(h.kind, h.value))
        if k not in numbers:
            per_kind[h.kind] = per_kind.get(h.kind, 0) + 1
            numbers[k] = per_kind[h.kind]
        parts.append(text[last:h.start])
        parts.append(f"[{tags[h.kind]} {numbers[k]}]")
        last = h.end
    parts.append(text[last:])
    found = [{"kind": kind, "count": per_kind[kind]} for kind in KINDS if kind in per_kind]
    return "".join(parts), found


def masked(text: str, language: str | None = None) -> str:
    return mask(text, language)[0]


def view(text: str, language: str | None = None) -> dict:
    """What the ticket page shows: which kinds were masked (with Hebrew labels) and the text the model gets."""
    out, found = mask(text, language)
    return {"found": [{**f, "label": LABELS_HE[f["kind"]]} for f in found], "model_text": out if found else ""}
