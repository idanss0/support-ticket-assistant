"""Files attached to a ticket (screenshots, logs, documents).

The bytes live in their own table (`attachments`, bytea) and are read only when someone downloads a file; the
ticket keeps a short list of the files (name, size, type, who, when). Without a database (tests, local runs) the
bytes stay in memory. Supabase Storage was not used because it needs the project's secret key, and the database
has room (a cap per environment keeps it that way).

Every file is checked by its content, not only by its name: the first bytes must match the type its extension
claims. Allowed: pictures (PNG, JPEG, GIF, WEBP; not SVG, which can carry scripts), PDF, Word / Excel /
PowerPoint without macros, plain text (txt, log, csv), ZIP of logs with no program files inside, and MP4 videos.
Files are never sent to the model.
"""
import io
import re
import secrets
import threading
import unicodedata
import zipfile
from datetime import datetime
from typing import Optional

from pydantic import BaseModel

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PER_TICKET = 10
MAX_TOTAL_BYTES = 100 * 1024 * 1024  # per environment (the free database has 500 MB for both)
MAX_NAME = 120

# extension -> (content type, kind). kind decides the check and how the page shows the file.
TYPES = {
    "png": ("image/png", "image"), "jpg": ("image/jpeg", "image"), "jpeg": ("image/jpeg", "image"),
    "gif": ("image/gif", "image"), "webp": ("image/webp", "image"),
    "pdf": ("application/pdf", "pdf"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "office"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "office"),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "office"),
    "txt": ("text/plain; charset=utf-8", "text"), "log": ("text/plain; charset=utf-8", "text"),
    "csv": ("text/csv; charset=utf-8", "text"),
    "zip": ("application/zip", "zip"),
    "mp4": ("video/mp4", "video"),
}
OFFICE_MAIN = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}
# program and script files a ZIP may not carry (it is passed on to the agent's computer as is)
BLOCKED_IN_ZIP = {
    "exe", "dll", "com", "bat", "cmd", "msi", "msp", "scr", "pif", "cpl", "ps1", "psm1", "vbs", "vbe", "js", "jse",
    "wsf", "wsh", "hta", "jar", "lnk", "reg", "sh", "bash", "py", "pl", "rb", "app", "dmg", "pkg", "deb", "rpm",
    "iso", "img", "vhd", "vhdx", "docm", "xlsm", "pptm", "dotm", "xlam", "svg", "html", "htm", "chm", "apk",
    "zip", "7z", "rar", "tar", "gz", "bz2", "xz", "cab",
}
MAX_ZIP_ENTRIES = 1000

HE = {
    "type": "סוג הקובץ לא נתמך. אפשר: תמונה (PNG, JPG, GIF, WEBP), PDF, Word, Excel, PowerPoint, TXT, LOG, CSV, ZIP או MP4",
    "content": "תוכן הקובץ לא מתאים לסוג שלו",
    "macro": "קבצי Office עם מאקרו לא נתמכים",
    "zip_exec": "בקובץ ה-ZIP יש קבצי הרצה או ארכיונים נוספים, ולכן הוא לא נשמר",
    "zip_encrypted": "קובץ ZIP מוצפן לא נתמך",
    "zip_many": "בקובץ ה-ZIP יש יותר מדי קבצים",
    "text": "קובץ טקסט חייב להיות בקידוד UTF-8",
    "empty": "הקובץ ריק",
    "big": "הקובץ גדול מ-10MB",
}


class Attachment(BaseModel):
    """What the ticket keeps about a file. The bytes are elsewhere (see the module doc)."""
    id: str
    name: str
    size: int
    type: str          # content type served on download
    kind: str          # image | pdf | office | text | zip | video
    by: str = ""       # agent id
    at: datetime


class Rejected(ValueError):
    """A file that fails the checks; the message is Hebrew and goes to the user as is."""


def clean_name(raw: str) -> str:
    """A safe file name: no folders, no control or path characters, at most MAX_NAME characters, extension kept."""
    name = unicodedata.normalize("NFC", (raw or "").replace("\\", "/").split("/")[-1])
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")  # control, format (bidi overrides)
    name = re.sub(r'[<>:"|?*]', "_", name).strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    if "." in name:
        stem, ext = name.rsplit(".", 1)
        ext = ext.lower()[:8]
    else:
        stem, ext = name, ""
    stem = stem[: MAX_NAME - len(ext) - 1].strip() or "file"
    return f"{stem}.{ext}" if ext else stem


def ext_of(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def check(name: str, data: bytes) -> tuple[str, str]:
    """(content type, kind) if the file may be kept, else Rejected with the reason in Hebrew."""
    if not data:
        raise Rejected(HE["empty"])
    if len(data) > MAX_FILE_BYTES:
        raise Rejected(HE["big"])
    ext = ext_of(name)
    if ext not in TYPES:
        raise Rejected(HE["type"])
    mime, kind = TYPES[ext]
    head = data[:16]
    ok = {
        "png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpg": head.startswith(b"\xff\xd8\xff"), "jpeg": head.startswith(b"\xff\xd8\xff"),
        "gif": head[:6] in (b"GIF87a", b"GIF89a"),
        "webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP",
        "pdf": data[:1024].lstrip().startswith(b"%PDF-"),
        "mp4": data[4:8] == b"ftyp",
    }
    if kind in ("image", "pdf", "video") and not ok[ext]:
        raise Rejected(HE["content"])
    if kind == "text":
        _check_text(data)
    if kind in ("office", "zip"):
        if not head.startswith(b"PK\x03\x04"):
            raise Rejected(HE["content"])
        _check_zip(data, ext)
    return mime, kind


def _check_text(data: bytes) -> None:
    if b"\x00" in data:
        raise Rejected(HE["text"])
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise Rejected(HE["text"])


def _check_zip(data: bytes, ext: str) -> None:
    """Reads only the ZIP's table of contents; nothing is unpacked on the server."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise Rejected(HE["content"])
    if len(infos) > MAX_ZIP_ENTRIES:
        raise Rejected(HE["zip_many"])
    names = [i.filename.replace("\\", "/") for i in infos]
    if ext in OFFICE_MAIN:
        if "[Content_Types].xml" not in names or not any(n.startswith(OFFICE_MAIN[ext]) for n in names):
            raise Rejected(HE["content"])
        if any(n.lower().endswith(("vbaproject.bin", "vbadata.xml")) or "activex" in n.lower() for n in names):
            raise Rejected(HE["macro"])
        return
    if any(i.flag_bits & 0x1 for i in infos):
        raise Rejected(HE["zip_encrypted"])
    for n in names:
        if n.endswith("/"):
            continue
        if ext_of(n.split("/")[-1]) in BLOCKED_IN_ZIP:
            raise Rejected(HE["zip_exec"])


def new_id() -> str:
    return "f" + secrets.token_hex(10)


class FileStore:
    """The bytes: in the database when there is one, else in memory."""

    def __init__(self) -> None:
        self._mem: dict[str, tuple[str, bytes]] = {}  # id -> (ticket_id, bytes)
        self._lock = threading.Lock()

    def put(self, db, ticket_row: dict, a: Attachment, data: bytes) -> None:
        if db is None:
            with self._lock:
                self._mem[a.id] = (ticket_row["id"], data)
            return
        db.add_attachment(ticket_row, a.id, a.name, a.type, a.size, data)

    def get(self, db, ticket_id: str, aid: str) -> Optional[bytes]:
        if db is None:
            got = self._mem.get(aid)
            return got[1] if got and got[0] == ticket_id else None
        return db.get_attachment(ticket_id, aid)

    def delete(self, db, ticket_row: dict, aid: str) -> None:
        if db is None:
            with self._lock:
                self._mem.pop(aid, None)
            return
        db.delete_attachment(ticket_row, aid)


files = FileStore()
