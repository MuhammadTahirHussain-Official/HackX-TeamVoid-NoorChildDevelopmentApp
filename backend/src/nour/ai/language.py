"""Language and script detection (§13.1). No trained model: script share plus function words."""

from __future__ import annotations

import re
from typing import Literal

Lang = Literal["en", "ur", "ur-Latn"]
ROMAN = frozenset(
    [
        "hai",
        "hain",
        "ka",
        "ki",
        "ke",
        "ko",
        "kya",
        "mera",
        "meri",
        "mere",
        "nahi",
        "nahin",
        "na",
        "bacha",
        "bachay",
        "bachi",
        "beta",
        "beti",
        "main",
        "mein",
        "mujhe",
        "aur",
        "se",
        "ho",
        "hoon",
        "hun",
        "kar",
        "karna",
        "karun",
        "karein",
        "raha",
        "rahi",
        "rahe",
        "tha",
        "thi",
        "wo",
        "woh",
        "yeh",
        "ye",
        "is",
        "us",
        "kaise",
        "kaisay",
        "kab",
        "kyun",
        "kyon",
        "kitna",
        "kitni",
        "aaj",
        "kal",
        "par",
        "bhi",
        "to",
        "toh",
        "ek",
        "aik",
        "ap",
        "aap",
        "apne",
        "deta",
        "deti",
        "leta",
        "leti",
        "jata",
        "jati",
        "bohat",
        "bahut",
        "thora",
        "wala",
        "liye",
        "sakte",
        "sakta",
        "jab",
        "agar",
        "phir",
    ]
)
ENGLISH = frozenset(
    [
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "my",
        "your",
        "his",
        "her",
        "he",
        "she",
        "it",
        "they",
        "i",
        "you",
        "we",
        "do",
        "does",
        "did",
        "not",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "what",
        "how",
        "when",
        "why",
        "can",
        "should",
        "this",
        "that",
        "have",
        "has",
        "will",
        "be",
        "at",
        "me",
        "him",
        "them",
        "so",
        "but",
        "if",
        "from",
        "about",
        "more",
        "there",
    ]
)


def detect(text: str, default: str = "en") -> str:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 3:
        return default
    urdu = sum(
        "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\ufb50" <= c <= "\ufeff" for c in letters
    )
    if urdu >= 0.6 * len(letters):
        return "ur"
    if urdu:  # code-mixed: whole words decide, so "screen time" inside an Urdu sentence stays Urdu
        tokens = re.findall(r"\w+", text)
        if 2 * sum(bool(re.search(r"[\u0600-\u06ff]", w)) for w in tokens) >= len(tokens):
            return "ur"
    words = re.findall(r"[a-z']+", text.lower())
    ru, en = sum(w in ROMAN for w in words), sum(w in ENGLISH for w in words)
    if ru == en:
        return default if default != "ur" else ("ur-Latn" if ru else "en")
    return "ur-Latn" if ru > en else "en"


def same_script(answer: str, lang: str) -> bool:
    """The reply must be in the language of the question; a few borrowed words are fine."""
    return detect(re.sub(r"\[S\d+\]|\{[A-Z_0-9]+\}", "", answer), lang) == lang
