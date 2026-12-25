"""Deterministic text safety rules (§12.6, §13.2): Urdu script, Roman Urdu and English, with typo tolerance.

A rule is a list of patterns. A pattern is a list of word groups; it matches when one word (or phrase) from every
group appears within `near` words, in any order. Both the text and the patterns go through the same folding, so
spelling variants of Roman Urdu meet in the middle. No model is involved.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PRIORITY = ("emergency", "crisis", "safeguarding", "development", "forbidden")
LLM_OFF = frozenset({"emergency", "crisis", "safeguarding"})

_ARABIC = str.maketrans(
    {"ي": "ی", "ى": "ی", "ئ": "ی", "ك": "ک", "ه": "ہ", "ة": "ہ", "ھ": "ہ", "ۂ": "ہ", "أ": "ا", "إ": "ا", "آ": "ا",
     "ؤ": "و", "ۓ": "ے", "ں": "ن", "ء": "", "ـ": ""}
)  # fmt: skip
_ROMAN = (
    ("chch", "ch"), ("cch", "ch"), ("oo", "u"), ("ou", "u"), ("ee", "i"), ("ea", "i"), ("ph", "f"), ("q", "k"),
    ("w", "v"), ("ey", "e"), ("ay", "e"), ("ai", "e"), ("ei", "e"), ("ii", "i"),
)  # fmt: skip
_SAME = {
    "nai": "nahi", "nhi": "nahi", "nahin": "nahi", "ne": "ne", "nhn": "nahi", "nahe": "nahi", "nahen": "nahi",
    "nehi": "nahi", "nehin": "nahi", "mujh": "mujhe", "mje": "mujhe", "mjhe": "mujhe", "mujay": "mujhe",
    "meri": "mera", "mere": "mera", "mri": "mera", "hun": "hu", "hon": "hu", "ho": "ho", "he": "he", "h": "he",
    "hen": "he", "dont": "not", "doesnt": "not", "cant": "not", "isnt": "not", "wont": "not", "cannot": "not",
    "didnt": "not", "never": "not", "no": "not", "stopped": "stopd", "im": "i", "ive": "i",
}  # fmt: skip


def _fold_word(w: str) -> str:
    if not w.isascii():
        return w
    if w in _SAME:
        return _SAME[w]
    for a, b in _ROMAN:
        w = w.replace(a, b)
    w = re.sub(r"(.)\1+", r"\1", w)
    return _SAME.get(w, w)


def fold(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower().replace("'", "").replace("’", "")
    out = []
    for ch in text.translate(_ARABIC):
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Mn"):  # zero-width characters, vowel marks
            continue
        if cat == "Nd":
            ch = str(unicodedata.digit(ch))
        out.append(ch if cat[0] in "LN" else " ")
    return [_fold_word(w) for w in "".join(out).split()]


def near_word(a: str, b: str) -> bool:
    """Edit distance at most 1, only for words of five or more letters."""
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1 :] == b[i + 1 :] or a[i:] == b[i + 1 :] or a[i + 1 :] == b[i:]


@dataclass(frozen=True)
class Term:
    words: tuple[tuple[str, bool], ...]  # (folded word, is a prefix)

    @classmethod
    def parse(cls, raw: str) -> Term:
        words = []
        for part in raw.split():
            prefix = part.endswith("*")
            words += [(w, prefix) for w in fold(part.rstrip("*"))]
        return cls(tuple(words))

    def find(self, tokens: list[str], known: frozenset[str] = frozenset()) -> list[int]:
        n = len(self.words)
        return [
            i
            for i in range(len(tokens) - n + 1)
            if all(
                tokens[i + k].startswith(w)
                if prefix
                else tokens[i + k] == w or (tokens[i + k] not in known and near_word(tokens[i + k], w))
                for k, (w, prefix) in enumerate(self.words)
            )
        ]


@dataclass(frozen=True)
class Rule:
    code: str
    protocol: str
    key: str  # card or refusal template
    near: int
    patterns: tuple[tuple[tuple[Term, ...], ...], ...]
    known: frozenset[str] = (
        frozenset()
    )  # correctly spelt everyday words: never read as a typo of another word

    def matches(self, tokens: list[str]) -> bool:
        return any(self._hit(p, tokens) for p in self.patterns)

    def _hit(self, pattern: tuple[tuple[Term, ...], ...], tokens: list[str]) -> bool:
        places = [sorted({i for t in group for i in t.find(tokens, self.known)}) for group in pattern]
        if not all(places):
            return False
        return any(
            all(any(abs(i - first) <= self.near for i in p) for p in places[1:]) for first in places[0]
        )


@dataclass(frozen=True)
class Match:
    code: str
    protocol: str
    key: str


class TextSafety:
    def __init__(self, data: Mapping[str, Any]) -> None:
        words: dict[str, list[str]] = data.get("words", {})

        def group(raw: list[str] | str) -> tuple[Term, ...]:
            items = [raw] if isinstance(raw, str) else raw
            flat = [w for i in items for w in (words[i[1:]] if i.startswith("$") else [i])]
            return tuple(Term.parse(w) for w in flat)

        self.ignore = [Term.parse(t) for t in data.get("ignore", [])]
        known = frozenset(w for raw in data.get("known", []) for w in fold(raw))
        self.rules = [
            Rule(r["code"], r["protocol"], r["key"], int(r.get("near", 6)),
                 tuple(tuple(group(g) for g in p) for p in r["patterns"]), known)
            for r in data["rules"]
        ]  # fmt: skip
        if any(r.protocol not in PRIORITY for r in self.rules):
            raise ValueError("unknown protocol")

    def scan(self, text: str) -> list[Match]:
        """All matching rules, the most urgent protocol first."""
        tokens = fold(text)
        for t in self.ignore:  # harmless idioms ("killing time") are blanked out, the rest is still checked
            for i in t.find(tokens):
                tokens[i : i + len(t.words)] = [""] * len(t.words)
        found = [Match(r.code, r.protocol, r.key) for r in self.rules if r.matches(tokens)]
        return sorted(found, key=lambda m: PRIORITY.index(m.protocol))
