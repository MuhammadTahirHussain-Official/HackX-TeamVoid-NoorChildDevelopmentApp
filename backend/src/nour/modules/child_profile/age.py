"""Age rules (D-01, D-02, FR-CHD-18). Month precision: age is computed on the 15th of the birth month."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

MIN_MONTHS = 24
MIN_MONTHS_FLAGGED = 18
MAX_MONTHS = 72  # refused at 72 (the programme covers 24–71 months)
AGE_OUT_NOTICE_WEEKS = 12


class AgeError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AgeCheck:
    months: int
    band: str
    under_24_starter: bool


def age_months(birth_year: int, birth_month: int, today: date) -> int:
    months = (today.year - birth_year) * 12 + (today.month - birth_month)
    if today.day < 15:
        months -= 1
    return months


def age_band(months: int) -> str:
    if months < MIN_MONTHS:
        return "18-23"
    if months < 36:
        return "24-35"
    if months < 48:
        return "36-47"
    return "48-71"


def check_registration(birth_year: int, birth_month: int, today: date, *, allow_under_24: bool) -> AgeCheck:
    if not 1 <= birth_month <= 12:
        raise AgeError("invalid_birth_month")
    if (birth_year, birth_month) > (today.year, today.month):
        raise AgeError("birth_in_future")
    months = age_months(birth_year, birth_month, today)
    if months >= MAX_MONTHS:
        raise AgeError("too_old")
    if months < MIN_MONTHS_FLAGGED or (months < MIN_MONTHS and not allow_under_24):
        raise AgeError("too_young")
    return AgeCheck(months, age_band(months), months < MIN_MONTHS)


def turns_72_on(birth_year: int, birth_month: int) -> date:
    return date(birth_year + 6, birth_month, 15)


def age_out_notice_on(birth_year: int, birth_month: int) -> date:
    return turns_72_on(birth_year, birth_month) - timedelta(weeks=AGE_OUT_NOTICE_WEEKS)
