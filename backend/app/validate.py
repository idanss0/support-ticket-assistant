"""Basic checks on contact details, shared by tickets and agents."""
import re

PHONE_CHARS = re.compile(r"^[0-9+()\- .]*$")
# plain characters only, so the address is safe inside a mailto: link (no ? & , ; quotes or spaces)
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


def clean_phone(v: str) -> str:
    """Basic check: digits, spaces and + - ( ) . only, with 7 to 15 digits. Empty is allowed."""
    v = (v or "").strip()
    if not v:
        return ""
    digits = sum(c.isdigit() for c in v)
    if not PHONE_CHARS.match(v) or not 7 <= digits <= 15:
        raise ValueError("phone: digits, spaces and + - ( ) only, 7 to 15 digits")
    return v


def clean_email(v: str) -> str:
    v = (v or "").strip()
    if v and not EMAIL.match(v):
        raise ValueError("email: not a valid address")
    return v.lower()
