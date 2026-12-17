"""ArteriQ Workstation versions: the list a ticket picks from, and a fictional upgrade history per site.

The product and its dates are fictional. The release notes (data/manuals) cover 4.2.0 to 4.2.3 and
4.1.2 is the version sites ran before 4.2. Release days below are invented for the demo history.

Tickets saved before the version field existed, and the generated demo history, get the version their site
would have run on the day the ticket was opened: each site takes every release a fixed number of days after it
came out (the lag comes from a hash of the site's name, so it is the same on every start and every server).
A new ticket always gets the version the agent picks.
"""
import hashlib
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

IL = ZoneInfo("Asia/Jerusalem")

RELEASES = [  # (version, fictional release day)
    ("4.1.2", date(2025, 9, 1)),
    ("4.2.0", date(2026, 3, 10)),
    ("4.2.1", date(2026, 6, 2)),
    ("4.2.2", date(2026, 8, 25)),
    ("4.2.3", date(2026, 11, 3)),
]
DEFAULT_VERSIONS = [v for v, _ in RELEASES]
VERSION_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
MAX_VERSIONS = 30

# A ticket that says the site still runs 3.x (for example "upgrade from version 3.8 to 4.2") is left without a
# version: the list starts at 4.1.2, and guessing one would contradict the ticket.
OLD_MAJOR = re.compile(r"(?:version|ver\.?|v|גרסה|גרסת|מגרסה)\s*3\.\d", re.IGNORECASE)


def vkey(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def sort_versions(vs) -> list[str]:
    return sorted(set(vs), key=vkey)


def site_lag_days(site: str) -> int:
    """Days between a release and the site installing it: 10 to 189, fixed per site."""
    h = int(hashlib.sha256(site.strip().lower().encode("utf-8")).hexdigest()[:8], 16)
    return 10 + h % 180


def version_at(site: str, when: datetime) -> str:
    """The version the site ran on that day, by the fictional upgrade history above."""
    day = when.astimezone(IL).date()
    lag = site_lag_days(site or "-")
    current = RELEASES[0][0]
    for v, released in RELEASES:
        if (day - released).days >= lag:
            current = v
    return current


def guess_version(site: str, text: str, when: datetime) -> str:
    """Version for a ticket saved without one: "" when the text says the site is still on 3.x."""
    return "" if OLD_MAJOR.search(text or "") else version_at(site, when)
