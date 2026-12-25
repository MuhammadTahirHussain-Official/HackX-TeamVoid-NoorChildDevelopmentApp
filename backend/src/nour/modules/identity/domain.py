"""Pure identity helpers: identifier normalisation (FR-ACC-03)."""

from __future__ import annotations

import re
import unicodedata

_ZW = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\u2060\ufeff\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
)
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")
_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalise_email(raw: str) -> str:
    """NFKC, strip zero-width/bidi characters and spaces, lower-case. Raises ValueError if malformed."""
    e = unicodedata.normalize("NFKC", raw).translate(_ZW).strip().lower()
    if not _EMAIL.match(e):
        raise ValueError("invalid_email")
    return e


def normalise_phone(raw: str) -> str:
    """Return E.164. Accepts 03xx-xxxxxxx, 923xxxxxxxxx, +92 3xx xxxxxxx and Urdu/Arabic-Indic digits."""
    s = unicodedata.normalize("NFKC", raw).translate(_ZW).translate(_DIGIT_MAP)
    s = re.sub(r"[\s\-().]", "", s)
    if s.startswith("00"):
        s = "+" + s[2:]
    if re.fullmatch(r"03\d{9}", s):
        s = "+92" + s[1:]
    elif re.fullmatch(r"923\d{9}", s):
        s = "+" + s
    if not re.fullmatch(r"\+[1-9]\d{7,14}", s):
        raise ValueError("invalid_phone")
    return s


def clean_display_name(raw: str) -> str:
    name = " ".join(unicodedata.normalize("NFC", raw).translate(_ZW).split())
    if not 1 <= len(name) <= 60:
        raise ValueError("invalid_display_name")
    return name
