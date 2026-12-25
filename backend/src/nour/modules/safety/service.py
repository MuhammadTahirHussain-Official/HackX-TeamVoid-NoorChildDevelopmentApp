"""Referral rules, cards, check-ins and text safety (M5, M6). No language model is involved anywhere here."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.content.library import Library, library, text_safety
from nour.modules.child_profile import age as agemod
from nour.modules.child_profile.models import Child, ProfileSnapshot
from nour.modules.household.models import Household, Member
from nour.modules.notifications.service import notify
from nour.modules.safety.models import OPEN_STATUSES, Checkin, ReferralEvent, SafetyEvent
from nour.rules_engine.json_logic import evaluate as rule_fires
from nour.rules_engine.text_safety import Match

CONTACTS = {
    "emergency": ("emergency",),
    "emergency_missing": ("emergency", "helpline_child_protection"),
    "crisis": ("emergency", "helpline_mental_health"),
    "crisis_soft": ("helpline_mental_health",),
    "safeguarding": ("emergency", "helpline_child_protection"),
    "hearing": ("audiology",),
    "urgent_medical": ("emergency", "public_hospital"),
}
DEFAULT_CONTACTS = ("developmental_paediatrics", "child_psychiatry", "speech_therapy")
REMINDER_DAYS, WEEKLY_DAYS, FREQUENT_REMINDERS = 3, 7, 5
ORDER = {"URGENT": 0, "PROMPT": 1, "ROUTINE": 2}


def content(settings: Settings) -> Library:
    return library(settings.content_path, settings.allow_sample_content)


def directory(
    lib: Library, today: date, *, city: str | None = None, types: tuple[str, ...] = ()
) -> list[Any]:
    """Only entries that a named person verified recently (FR-REF-06)."""
    ages = lib.directory["max_age_days"]
    out = []
    for e in lib.directory["entries"]:
        seen = e.get("verified_at")
        if not (seen and e.get("verified_by") and e.get("phone")):
            continue
        if (today - date.fromisoformat(str(seen))).days > ages.get(e["type"], ages["other"]):
            continue
        if (types and e["type"] not in types) or (city and e["city"] not in ("all", city.lower())):
            continue
        out.append(
            {k: e.get(k) for k in ("name", "type", "city", "phone", "url")} | {"verified_at": str(seen)}
        )
    return out


def card(lib: Library, key: str, locale: str, child_name: str, today: date, **extra: Any) -> dict[str, Any]:
    title, body, *steps = (t.replace("{CHILD}", child_name) for t in lib.cards[key][locale])
    contacts = directory(lib, today, types=CONTACTS.get(key, DEFAULT_CONTACTS))
    sample = lib.review_status != "approved"
    return {
        "key": key,
        "title": title,
        "body": body,
        "steps": steps,
        "contacts": contacts,
        "sample": sample,
        **extra,
    }


def scan_text(settings: Settings, text: str) -> list[Match]:
    return text_safety(settings.content_path).scan(text)


async def record_text_match(session: AsyncSession, member: Member, match: Match, source: str) -> None:
    """Log that a rule fired (never the text). Emergencies tell the guardians; a crisis stays private (FR-REF-07)."""
    session.add(
        SafetyEvent(
            household_id=member.household_id,
            member_id=member.id,
            rule_code=match.code,
            protocol=match.protocol,
            source_type=source,
        )
    )
    if match.protocol == "emergency":
        await _tell_guardians(session, member.household_id, "safety_urgent", except_member=member.id)


async def _tell_guardians(
    session: AsyncSession, household_id: uuid.UUID, kind: str, except_member: uuid.UUID | None = None
) -> None:
    rows = await session.scalars(
        select(Member).where(Member.household_id == household_id, Member.status == "active")
    )
    for m in rows:
        if m.is_guardian and m.user_id is not None and m.id != except_member:
            notify(session, m.user_id, kind, link="/support", urgent=True)


async def facts_for(session: AsyncSession, child: Child, today: date) -> dict[str, Any]:
    """Profile facts, then newer check-in answers on top. Missing stays missing: never 'safe' (FR-CHD-04)."""
    snap = await session.scalar(
        select(ProfileSnapshot).where(ProfileSnapshot.child_id == child.id, ProfileSnapshot.is_current)
    )
    facts: dict[str, Any] = {"age_months": agemod.age_months(child.birth_year, child.birth_month, today)}
    if snap is not None:
        facts |= snap.facts
        if snap.communication_level is not None:
            facts["communication_level"] = snap.communication_level
        strong = [s for s in snap.sensory_avoids if s.get("strength") == "strong"]
        if strong:
            facts["strong_sensory"] = True
    rows = await session.scalars(
        select(Checkin).where(Checkin.child_id == child.id).order_by(Checkin.submitted_at)
    )
    for r in rows:
        facts |= r.facts
    return facts


async def evaluate(
    session: AsyncSession, settings: Settings, child: Child, now: datetime, source: str
) -> list[str]:
    """Run every referral rule on the current facts; returns the codes of newly created events (SAF-10..16)."""
    household = await session.get(Household, child.household_id)
    assert household is not None
    await session.flush()
    today = now.astimezone(ZoneInfo(household.timezone)).date()
    lib = content(settings)
    facts = await facts_for(session, child, today)
    events = list(await session.scalars(select(ReferralEvent).where(ReferralEvent.child_id == child.id)))
    seen_expert = child.in_therapy or child.diagnosis_status in ("diagnosed_asd", "diagnosed_other")
    fired: list[str] = []
    for rule in lib.referral_rules:
        if rule_fires(rule.when, facts) is not True:
            continue
        mine = [e for e in events if e.rule_code == rule.code]
        if any(e.status in OPEN_STATUSES or e.facts == facts for e in mine):
            continue  # already open, or already dealt with and nothing has changed since
        session.add(
            ReferralEvent(
                child_id=child.id,
                household_id=child.household_id,
                rule_code=rule.code,
                rules_version=lib.referral_version,
                tier=rule.tier,
                card_key=rule.card if rule.always_full or not seen_expert else "therapist",
                source_type=source,
                facts=facts,
                next_reminder_at=now + timedelta(days=REMINDER_DAYS),
            )
        )
        fired.append(rule.code)
        if rule.tier != "ROUTINE":
            await _tell_guardians(session, child.household_id, "referral_new")
    return fired


def event_out(lib: Library, e: ReferralEvent, child: Child, locale: str, today: date) -> dict[str, Any]:
    return card(
        lib, e.card_key, locale, child.nickname, today,
        event_id=str(e.id), tier=e.tier, status=e.status, created_at=e.created_at.isoformat(),
    )  # fmt: skip


async def open_events(session: AsyncSession, child_id: uuid.UUID) -> list[ReferralEvent]:
    rows = await session.scalars(
        select(ReferralEvent).where(
            ReferralEvent.child_id == child_id, ReferralEvent.status.in_(OPEN_STATUSES)
        )
    )
    return sorted(rows, key=lambda e: (ORDER[e.tier], e.created_at))


async def remind(session: AsyncSession, now: datetime) -> int:
    """Reminders every 3 days, then weekly, until acknowledged: never tied to the plan's state (D-23)."""
    rows = list(
        await session.scalars(
            select(ReferralEvent)
            .where(ReferralEvent.status.in_(("new", "seen")), ReferralEvent.next_reminder_at <= now)
            .with_for_update(skip_locked=True)
        )
    )
    for e in rows:
        await _tell_guardians(session, e.household_id, "referral_reminder")
        e.reminders_sent += 1
        days = REMINDER_DAYS if e.reminders_sent < FREQUENT_REMINDERS else WEEKLY_DAYS
        e.next_reminder_at = now + timedelta(days=days)
    return len(rows)


def milestone_items(lib: Library, months: int) -> list[dict[str, Any]]:
    """The list for the child's age, or nothing after 60 months (FR-CHK-01)."""
    if months > lib.checkins["max_age"]:
        return []
    fits = [b for b in lib.checkins["milestones"] if b["from"] <= months]
    return list(fits[-1]["items"]) if fits else []


def milestone_facts(items: list[dict[str, Any]], answers: Mapping[str, Any]) -> dict[str, Any]:
    given = [answers.get(i["code"]) for i in items]
    not_yet = given.count("not_yet")
    unsure = any(a not in ("yes", "not_yet") for a in given)
    facts = {} if not items or (not_yet == 0 and unsure) else {"milestones_not_yet": not_yet}
    return facts | {k: answers[k] for k in CONCERNS if answers.get(k) in ("yes", "no", "unknown")}


CONCERNS = ("uses_gestures", "rare_eye_contact", "repeats_movements", "repeats_phrases")
CONFIRMED: dict[str, dict[str, Any]] = {
    "regression": {"confirmed_regression": True},
    "name": {"D.responds_to_name": "rarely"},
    "hearing": {"confirmed_hearing": True, "K.hearing_tested": "yes_concern"},
    "gestures": {"uses_gestures": "no"},
}


def confirm_facts(topic: str, answers: Mapping[str, str]) -> dict[str, Any] | None:
    """Facts from the three questions (§12.6). None = only when ill or tired: watch for a week."""
    if answers["stopped"] == "no":
        return {}
    return None if answers["when"] == "only_ill_tired" else CONFIRMED[topic]
