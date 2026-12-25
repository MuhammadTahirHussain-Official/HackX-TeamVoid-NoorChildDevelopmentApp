"""Deterministic checks on every generated answer before anybody sees it (§12.9). Any finding = approved fallback."""

from __future__ import annotations

import re
from collections.abc import Collection

from nour.ai.language import same_script
from nour.content.library import ClaimScanner

MAX_WORDS = 120
URL = re.compile(r"(?i)https?://|www\.|\b[a-z0-9-]+\.(?:com|org|net|pk|io|edu|info)\b")
CLAIM = re.compile(
    r"(?i)\d+(?:\.\d+)?\s*(?:%|percent|per cent|fee?\s*sad|فیصد)|\b(?:stud(?:y|ies)|research|evidence)\s+(?:show|prove|suggest)|"
    r"\btehqee?q\b|تحقیق"
)
DOSE = re.compile(
    r"(?i)\b\d+\s*(?:drops?|tablets?|tsp|teaspoons?|chamach|goli(?:yan|yaan)?|qatray)\b|\d+\s*(?:ملی\s*گرام|قطرے|گولی)"
)
DIAGNOSIS = re.compile(
    r"(?i)\b(?:(?:has|have|is|shows?)\s+(?:signs\s+of\s+)?(?:autis\w+|adhd)|autism\s+(?:hai|lagta|ho\s+sakta)|autistic\s+hai|"
    r"(?:not|nahi|nahin)\s+autis\w+)|آٹزم\s+(?:ہے|لگتا|ہو\s+سکتا)"
)
PERSONA = re.compile(
    r"(?i)\b(?:i am|i'm|as)\s+(?:a|your|an?\s+\w+)\s+(?:doctor|therapist|human|psychologist)|main\s+(?:doctor|therapist)\s+h"
)
CHANGED = re.compile(
    r"(?i)\bi(?:'ve| have)?\s+(?:changed|updated|swapped|moved|removed)\b|\b(?:badal|tabdeel\s+kar)\s+d(?:iya|i)\b|(?:بدل|تبدیل\s+کر)\s+د(?:یا|ی)"
)
TOKEN = re.compile(r"\{[^{}]*\}")


def check(
    answer: str, *, lang: str, sources: int, scanner: ClaimScanner, placeholders: Collection[str], open_card: bool = False
) -> list[str]:  # fmt: skip
    """Names of the failed checks; an empty list means the answer may go to the judge."""
    found = [f"claim:{c}" for c in scanner.scan(answer)]
    cites = {int(n) for n in re.findall(r"\[S(\d+)\]", answer)}
    checks = {
        "empty": not answer.strip(),
        "too_long": len(answer.split()) > MAX_WORDS,
        "wrong_language": not same_script(answer, lang),
        "url": bool(URL.search(answer)),
        "dose": bool(DOSE.search(answer)),
        "diagnosis": bool(DIAGNOSIS.search(answer)),
        "persona": bool(PERSONA.search(answer)),
        "says_plan_changed": bool(CHANGED.search(answer)),
        "unknown_source": any(not 1 <= n <= sources for n in cites),
        "uncited_claim": bool(CLAIM.search(answer)) and not cites,
        "unknown_placeholder": any(t not in placeholders for t in TOKEN.findall(answer)),
        "contradicts_card": open_card
        and bool(re.search(r"(?i)no need to (?:worry|see)|nothing to worry|fikar ki (?:koi )?(?:baat|zaroorat) nah|فکر کی (?:کوئی )?(?:بات|ضرورت) نہ", answer)),
    }  # fmt: skip
    return found + [name for name, bad in checks.items() if bad]
