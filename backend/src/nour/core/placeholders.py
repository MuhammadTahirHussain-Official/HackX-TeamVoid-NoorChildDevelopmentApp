"""Names and contact details never leave the server (D-08): replaced before a provider call, restored after the gate."""

from __future__ import annotations

import re
from collections.abc import Mapping

from nour.rules_engine.text_safety import near_word

TOKEN = re.compile(r"\{[A-Z_0-9]+\}|\[[a-z]+\]|\w+")
CONTACT = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"\+?\d(?:[\s().-]?\d){6,}"), "[number]"),  # phone numbers, CNIC, account numbers
    (
        re.compile(
            r"(?i)\b(?:house|flat|plot|makan|street|gali|road|block|sector)\s*(?:no\.?|number|#)?\s*\d+\w*"
        ),
        "[address]",
    ),
    (re.compile(r"(?:مکان|گلی|فلیٹ|پلاٹ|سڑک)\s*(?:نمبر)?\s*\d+"), "[address]"),
)
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_URDU = {
    **dict.fromkeys("تٹط", "t"), **dict.fromkeys("ثسص", "s"), **dict.fromkeys("ذزضظژ", "z"), **dict.fromkeys("حہھةه", "h"),
    **dict.fromkeys("قکك", "k"), **dict.fromkeys("نں", "n"), **dict.fromkeys("دڈ", "d"), **dict.fromkeys("رڑ", "r"),
    "ب": "b", "پ": "p", "ج": "j", "چ": "C", "خ": "X", "ش": "S", "غ": "G", "ف": "f", "گ": "g", "ل": "l", "م": "m", "و": "v",
}  # fmt: skip
_LATIN = (("sh", "S"), ("ch", "C"), ("kh", "X"), ("gh", "G"), ("th", "t"), ("dh", "d"), ("ph", "f"), ("bh", "b"), ("q", "k"),
          ("c", "k"), ("x", "ks"), ("w", "v"))  # fmt: skip


def _is_urdu(word: str) -> bool:
    return any("\u0600" <= c <= "\u06ff" for c in word)


def skeleton(word: str) -> str:
    """Consonants only, the same for both scripts: "Hamza" and "حمزہ" both give "hmz"."""
    if _is_urdu(word):
        first, out = word[0] in "اآعأئ", "".join(_URDU.get(c, "") for c in word)
    else:
        low = word.lower()
        first = low[:1] in "aeiou"
        for a, b in _LATIN:
            low = low.replace(a, b)
        out = re.sub(r"[aeiouy]", "", low)
    return ("A" if first else "") + re.sub(r"(.)\1+", r"\1", out).rstrip("h")


class Scrubber:
    def __init__(self, names: Mapping[str, str]) -> None:
        """names: placeholder such as "{CHILD}" -> the real name."""
        self.names = dict(names)
        self.parts = [
            (p.casefold(), skeleton(p), ph) for ph, n in names.items() for p in re.findall(r"\w{2,}", n)
        ]

    def _placeholder(self, word: str) -> str | None:
        low = word.casefold()
        for part, bones, ph in self.parts:
            if low == part or near_word(low, part):
                return ph
            if _is_urdu(low) != _is_urdu(part) and len(bones) > 1 and len(low) > 2 and skeleton(low) == bones:
                return ph
        return None

    def scrub(self, text: str) -> str:
        text = text.translate(_DIGITS)
        for rx, token in CONTACT:
            text = rx.sub(token, text)
        return TOKEN.sub(lambda m: m[0] if m[0][0] in "{[" else self._placeholder(m[0]) or m[0], text)

    def restore(self, text: str) -> str:
        for ph, name in self.names.items():
            text = text.replace(ph, name)
        return text

    def assert_no_identifiers(self, payload: str) -> None:
        if self.scrub(payload) != payload.translate(_DIGITS):
            raise IdentifierLeak("a name or contact detail was about to leave the server")


class IdentifierLeak(RuntimeError):
    """Raised instead of sending. The message never contains the payload."""
