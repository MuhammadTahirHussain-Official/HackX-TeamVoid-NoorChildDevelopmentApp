"""Search over approved content in the reply language only (§12.10, D-32).

Two rankings (words weighted by rarity, and letter triples for spelling variants) merged by reciprocal rank.
The corpus is small (about 70 pieces per language), so it lives in memory and cannot drift from the content files.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from nour.content.library import Library
from nour.rules_engine.text_safety import fold

MIN_COVER = 0.22
PLACEHOLDER = re.compile(r"\{[A-Z_]+\w*\}|\[[a-z]+\]")


def _stem(text: str, lang: str) -> str:
    """Cries, cried and crying are one word. Only English endings; the letter triples cover the rest."""
    if lang != "en":
        return text
    text = re.sub(r"(?<=\w{3})(?:ing|ed|es|s)\b", "", text.lower())
    return re.sub(r"(?<=\w{2})y\b", "i", text)


STOP = {
    lang: set(fold(_stem(words, lang)))
    for lang, words in {
        "en": "the a an is are was my your his her he she it they i you we do does did not and or of to in on for with what how when why "
        "can should this that have has will be at me him them so but if from about child kid baby son daughter make made fun tell want get thing idea instead",
        "ur": "ہے ہیں کا کی کے کو کیا میرا میری میرے نہیں بچہ بچے بیٹا بیٹی میں مجھے اور سے ہو ہوں کر کرنا کروں کریں رہا رہی رہے تھا تھی وہ یہ اس کیسے کب کیوں پر بھی تو ایک آپ اپنے جب اگر پھر کرتا کرتی دے",
        "ur-Latn": "hai hain ka ki ke ko kya mera meri mere nahi nahin bacha bachay beta beti main mein mujhe aur se ho hoon kar karna karun karein "
        "raha rahi rahe tha thi wo woh yeh is us kaise kab kyun par bhi to ek aik aap apne jab agar phir karta karti de",
    }.items()
}


def _split(text: str, lang: str) -> list[str]:
    """English is matched before folding: folding is made for Roman Urdu and turns "eat" into "it"."""
    return re.findall(r"[a-z]+", _stem(text, lang)) if lang == "en" else fold(text)


# Everyday words for the same thing. Parents write "dinner" or "eat time", the guide says "mealtime".
SAME = {
    lang: {w: name for name, words in groups.items() for w in _split(words, lang)}
    for lang, groups in {
        "en": {
            "meal": "meal meals mealtime mealtimes eat eats eating ate eaten food foods feed feeding lunch dinner breakfast supper hungry",
            "screen": "screen screens mobile mobiles phone phones tv television youtube cartoon cartoons tablet ipad video videos",
            "sleep": "sleep sleeps sleeping slept asleep bedtime nap naps night nights",
            "bath": "bath baths bathe bathing bathtime shower",
        },
        "ur": {
            "khana": "کھانا کھانے کھاتا کھاتی کھائے کھلانا کھلانے روٹی ناشتہ",
            "screen": "موبائل فون ٹی وی کارٹون اسکرین یوٹیوب ویڈیو",
            "neend": "نیند سونا سونے سوتا سوتی",
            "nahana": "نہانا نہانے نہاتا نہاتی نہلانا نہلانے",
        },
        "ur-Latn": {
            "khana": "khana khane khata khati khaye khilana khilane roti nashta",
            "screen": "mobile phone tv cartoon screen youtube video",
            "neend": "neend sona sone sota soti",
            "nahana": "nahana nahane nahata nahati nahlana nahlane",
        },
    }.items()
}


@dataclass(frozen=True)
class Chunk:
    slug: str
    kind: Literal["guide", "activity", "strategy"]
    title: str
    text: str
    age: tuple[int, int] = (0, 999)
    needs: str = ""  # topics that must all be in the question, for a guide about one situation
    phrases: str = ""  # example questions written with the guide: searched, never shown or sent


class Index:
    def __init__(self, chunks: list[Chunk], lang: str) -> None:
        self.chunks, self.lang = chunks, lang
        self.words = [Counter(self._words(f"{c.title} {c.title} {c.text} {c.phrases}")) for c in chunks]
        self.needs = [set(self._words(c.needs)) for c in chunks]
        self.grams = [self._grams(f"{c.title} {c.text} {c.phrases}") for c in chunks]
        # Guides about one situation repeat their topic; they must not make it look common everywhere.
        df = Counter(w for ws, c in zip(self.words, chunks, strict=True) if not c.needs for w in ws)
        self.idf = {w: math.log(1 + len(chunks) / n) for w, n in df.items()}
        self.mean = sum(ws.total() for ws in self.words) / max(1, len(chunks))

    def _words(self, text: str) -> list[str]:
        text, same = PLACEHOLDER.sub(" ", text), SAME[self.lang]
        topics = [same[w] for w in _split(text, self.lang) if w in same]
        if self.lang == "en":
            text = " ".join(w for w in re.findall(r"\w+", _stem(text, "en")) if w not in same)
        rest = [w[:6] for w in fold(text) if w not in STOP[self.lang] and w not in same and len(w) > 1]
        return topics + rest

    def _grams(self, text: str) -> set[str]:
        return {w[i : i + 3] for w in self._words(text) for i in range(max(1, len(w) - 2))}

    def alike(self, a: str, b: str) -> float:
        """How much two texts share, from 0 to 1, by the words that carry meaning."""
        x, y = set(self._words(a)), set(self._words(b))
        return len(x & y) / min(len(x), len(y)) if x and y else 0.0

    def search(
        self, query: str, months: int | None = None, hidden: frozenset[str] = frozenset(), k: int = 4
    ) -> list[Chunk]:
        words, grams = set(self._words(query)), self._grams(query)
        if not words:
            return []
        rare = math.log(1 + len(self.chunks))
        topics = set(SAME[self.lang].values())  # the topic counts more than the words around it
        weight = {w: self.idf.get(w, rare) * (2 if w in topics else 1) for w in words}
        total = sum(weight.values())
        by_word, by_gram, cover = {}, {}, {}
        for i, c in enumerate(self.chunks):
            if (
                not self.needs[i] <= words
                or c.slug in hidden
                or (months is not None and not c.age[0] <= months <= c.age[1])
            ):
                continue
            ws = self.words[i]
            size = 1.2 * (0.25 + 0.75 * ws.total() / self.mean)
            by_word[i] = sum(weight[w] * ws[w] * 2.2 / (ws[w] + size) for w in words if w in ws)
            by_gram[i] = len(grams & self.grams[i]) / (len(grams) + 1)
            cover[i] = max(sum(weight[w] for w in words if w in ws) / total, by_gram[i] - 0.35)
        merged: Counter[int] = Counter()
        for ranking in (by_word, by_gram):
            for place, i in enumerate(sorted(ranking, key=lambda i: -ranking[i])):
                merged[i] += 1 / (60 + place)  # type: ignore[assignment]
        return [self.chunks[i] for i, _ in merged.most_common() if cover[i] >= MIN_COVER][:k]


def build_index(lib: Library, lang: str) -> Index:
    chunks = [
        Chunk(
            d.slug,
            "guide",
            d.title[lang],
            d.body[lang],
            needs=d.needs.get(lang, ""),
            phrases=" ".join(d.q[lang]),
        )
        for d in lib.documents.values()
    ]
    for a in lib.activities.values():
        title, success, *steps = a.get(lang)
        chunks.append(Chunk(a.slug, "activity", title, " ".join([*steps, success]), (a.age[0], a.age[1])))
    for s in lib.strategies.values():
        title, text = s.get(lang)
        chunks.append(Chunk(s.slug, "strategy", title, text))
    return Index(chunks, lang)


@lru_cache(maxsize=8)
def _cached(version: str, lang: str) -> Index:
    return build_index(_LIBS[version], lang)


_LIBS: dict[str, Library] = {}


def index_for(lib: Library, lang: str) -> Index:
    _LIBS[lib.version] = lib
    return _cached(lib.version, lang)
