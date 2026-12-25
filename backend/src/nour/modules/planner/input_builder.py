"""Assemble a `PlannerInput` (§10.4) from M2/M3/M4 data: `child_profile.context_for_planner` + `routines.availability`.

Privacy: the input carries pseudonymous refs (`C1`, `M1`…), never names, and only free/flexible/with-child windows
for adults, never their busy block types (D-07, D-08). Catalogue, goals and history are filled from P4/P7 on.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core.clock import Clock
from nour.core.ratelimit import RateLimiter
from nour.modules.child_profile import age as agemod
from nour.modules.child_profile.models import (
    AWAY_TYPES,
    Child,
    ProfileSnapshot,
    ScreenTrigger,
    TimelineBlock,
    TimePreference,
)
from nour.modules.household.models import Household, Member
from nour.modules.routines.availability import week_dates
from nour.modules.routines.grid import fmt
from nour.modules.routines.models import CalendarException, RoutineProfile
from nour.modules.routines.service import RoutineService
from nour.planner_engine import contract as c

PLANNER_VERSION = "1.0.0"
LIVE = ("active", "removal_pending")
AWAY_KIND = {"daycare_school": "daycare", "madrassa": "madrassa", "therapy": "therapy", "visiting": "visit"}
ANCHOR_TYPES = {"bath": "bath", "dressing": "dressing", "travel": "travel", "errands": "chores"}


class MissingInputs(Exception):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(", ".join(missing))
        self.missing = missing


@dataclass(frozen=True)
class Refs:
    child: dict[uuid.UUID, str]
    members: dict[uuid.UUID, str]


def seed_for(household_id: uuid.UUID, week_start: date) -> int:
    digest = hashlib.sha256(f"{household_id}:{week_start.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % (2**31)


def _mask(day_scope: str, day_of_week: int | None) -> int:
    if day_scope == "dow":
        assert day_of_week is not None
        return 1 << day_of_week
    return 96 if day_scope == "weekend" else 31


def _hhmm(minutes: int) -> str:
    return fmt(minutes)


async def planned_members(session: AsyncSession, household_id: uuid.UUID) -> list[Member]:
    rows = await session.scalars(
        select(Member)
        .where(Member.household_id == household_id, Member.status.in_(LIVE), Member.plan_participant)
        .order_by(Member.created_at, Member.id)
    )
    return list(rows)


async def member_refs(session: AsyncSession, household_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """The same pseudonyms the planner input uses."""
    return {m.id: f"M{i + 1}" for i, m in enumerate(await planned_members(session, household_id))}


async def build_planner_input(
    session: AsyncSession,
    settings: Settings,
    clock: Clock,
    limiter: RateLimiter,
    household_id: uuid.UUID,
    week_start: date,
    trigger: str = "manual",
    programme_week: int = 1,
) -> c.PlannerInput:
    household = await session.get(Household, household_id)
    if household is None or household.status == "deleted":
        raise MissingInputs(["household"])
    child = await session.scalar(
        select(Child).where(Child.household_id == household_id, Child.status == "active").order_by(Child.id)
    )
    if child is None:
        raise MissingInputs(["child"])
    snap = await session.scalar(
        select(ProfileSnapshot).where(ProfileSnapshot.child_id == child.id, ProfileSnapshot.is_current)
    )
    missing: list[str] = []
    if child.intake_submitted_at is None or snap is None:
        missing.append("intake_submitted")
    elif snap.communication_level is None:
        missing.append("D.communication_level")
    if snap is not None and (snap.wake_time is None or snap.bed_time is None):
        missing.append("B.wake_bed_time")
    if snap is not None and not snap.interest_tags:
        missing.append("L.interests")
    members = await planned_members(session, household_id)
    routines = {
        p.member_id: p
        for p in await session.scalars(
            select(RoutineProfile).where(RoutineProfile.member_id.in_([m.id for m in members]))
        )
    }
    planned = [m for m in members if m.id in routines]
    if not planned:
        missing.append("routine")
    if missing:
        raise MissingInputs(missing)
    assert snap is not None
    assert snap.wake_time is not None
    assert snap.bed_time is not None
    assert snap.communication_level is not None

    tz = ZoneInfo(household.timezone)
    today = clock.now().astimezone(tz).date()
    months = agemod.age_months(child.birth_year, child.birth_month, max(today, week_start))
    refs = Refs({child.id: "C1"}, {m.id: f"M{i + 1}" for i, m in enumerate(members)})
    rsvc = RoutineService(session, settings, clock, limiter)

    member_inputs: list[c.MemberIn] = []
    for m in planned:
        prof = routines[m.id]
        _, blocks = await rsvc.member_blocks(m.id)
        exceptions = await rsvc.member_exceptions(household_id, m.id)
        windows: list[c.MemberWindow] = []
        leisure: list[c.LeisureWindow] = []
        for d in week_dates(week_start):
            av = rsvc.compute_day(prof, blocks, d, exceptions)
            for s, e in av.free:
                energy = next((v for (es, ee), v in av.energy.items() if es < e and ee > s), None)
                windows.append(
                    c.MemberWindow(date=d, start=_hhmm(s), end=_hhmm(e), kind="free", energy=energy)
                )
            for s, e in av.flexible:
                windows.append(
                    c.MemberWindow(
                        date=d, start=_hhmm(s), end=_hhmm(e), kind="flexible", can_include_child=True
                    )
                )
            for s, e in av.already_with_child:
                windows.append(
                    c.MemberWindow(
                        date=d,
                        start=_hhmm(s),
                        end=_hhmm(e),
                        kind="already_with_child",
                        can_include_child=True,
                    )
                )
            for s, e in av.leisure_screen:
                leisure.append(c.LeisureWindow(date=d, start=_hhmm(s), end=_hhmm(e)))
        member_inputs.append(
            c.MemberIn(
                member_ref=refs.members[m.id],
                household_role=m.household_role,
                account_state=m.account_state,
                relationship=m.relationship,
                is_16_plus=True,  # guardians are adults; caregivers attest 16+ when they join (§3.3)
                can_run=list(m.can_run),
                employment=prof.employment,
                plan_participant=m.plan_participant,
                routine_source="estimated_by_other" if prof.source == "estimated_by_other" else "self",
                windows=windows,
                leisure_screen_windows=leisure,
                prefers_domains=list(prof.prefers_domains),
                preferred_activity_types=list(prof.preferred_activity_types),
                max_sessions_per_day_override=prof.max_sessions_per_day_override,
                realistic_minutes_per_day=prof.realistic_child_minutes_per_day,
            )
        )

    timeline = list(await session.scalars(select(TimelineBlock).where(TimelineBlock.child_id == child.id)))
    prefs = list(await session.scalars(select(TimePreference).where(TimePreference.child_id == child.id)))
    triggers = list(
        await session.scalars(
            select(ScreenTrigger).where(ScreenTrigger.child_id == child.id, ScreenTrigger.active)
        )
    )

    def rng(b: TimelineBlock) -> dict[str, object]:
        return {
            "dow_mask": _mask(b.day_scope, b.day_of_week),
            "start": _hhmm(b.start_min),
            "end": _hhmm(b.end_min),
        }

    anchors: list[c.RoutineAnchor] = []
    for b in timeline:
        present = [refs.members[x] for x in b.who_usually_present if x in refs.members]
        kind = (
            b.meal_anchor if b.block_type == "meal" and b.meal_anchor != "snack" else None
        ) or ANCHOR_TYPES.get(b.block_type)
        if kind:
            anchors.append(
                c.RoutineAnchor(
                    anchor_id=f"A{len(anchors) + 1}",
                    dow_mask=_mask(b.day_scope, b.day_of_week),
                    time=_hhmm(b.start_min),
                    type=kind,
                    who_usually_present=present,
                )
            )
    bed = snap.bed_time.hour * 60 + snap.bed_time.minute
    anchors.append(
        c.RoutineAnchor(
            anchor_id=f"A{len(anchors) + 1}", dow_mask=127, time=_hhmm(bed - bed % 15), type="bedtime"
        )
    )

    wake = snap.wake_time.hour * 60 + snap.wake_time.minute
    weekday_screen = snap.screen_min_weekday or 0
    weekend_screen = snap.screen_min_weekend if snap.screen_min_weekend is not None else weekday_screen
    child_in = c.ChildIn(
        child_ref="C1",
        age_months=months,
        age_band=agemod.age_band(months),
        communication_level=snap.communication_level,
        word_count_band=snap.word_count_band,
        play_level=snap.play_level or 1,  # unknown -> the more conservative level (IL-21)
        daily_living_level=snap.daily_living_level or 1,
        wake_time=_hhmm(wake + (-wake) % 15),  # awake window rounds inward
        bed_time=_hhmm(bed - bed % 15),
        naps=[c.TimeRange(**rng(b)) for b in timeline if b.block_type == "nap"],
        meals=[c.Meal(**rng(b), anchor=b.meal_anchor) for b in timeline if b.block_type == "meal"],
        away_blocks=[
            c.AwayBlock(**rng(b), kind=AWAY_KIND[b.block_type])
            for b in timeline
            if b.block_type in AWAY_TYPES
        ],
        best_windows=[
            c.TimeRange(dow_mask=p.dow_mask, start=_hhmm(p.start_min), end=_hhmm(p.end_min))
            for p in prefs
            if p.kind == "best"
        ],
        worst_windows=[
            c.Worst(dow_mask=p.dow_mask, start=_hhmm(p.start_min), end=_hhmm(p.end_min), reason=p.reason)
            for p in prefs
            if p.kind == "worst" and p.confirmed_at is not None  # derived ones count only once confirmed
        ],
        interests=list(snap.interest_tags),
        sensory_seeks=list(snap.sensory_seeks),
        sensory_avoids=[c.SensoryAvoid(**x) for x in snap.sensory_avoids],
        calming_strategies=list(snap.calming_strategies),
        materials_at_home=list(snap.materials),
        screen_baseline_min_per_day=round((weekday_screen * 5 + weekend_screen * 2) / 7),
        screen_triggers=[
            c.ScreenTriggerIn(
                trigger_id=f"T{i + 1}",
                dow_mask=t.dow_mask,
                start=_hhmm(t.start_min),
                end=_hhmm(t.end_min),
                context=t.context,
                who_gives_member_ref=refs.members.get(t.who_gives_member_id)
                if t.who_gives_member_id
                else None,
                child_self=t.child_self,
            )
            for i, t in enumerate(triggers)
        ],
        in_therapy=child.in_therapy,
    )

    exceptions_rows = await session.scalars(
        select(CalendarException).where(
            CalendarException.household_id == household_id,
            CalendarException.date_to >= week_start,
            CalendarException.date_from <= week_start + timedelta(days=6),
        )
    )
    return c.PlannerInput(
        meta=c.Meta(
            run_id=str(uuid.uuid4()),
            planner_version=PLANNER_VERSION,
            ruleset_version="none",
            catalogue_version="none",
            week_start=week_start,
            programme_week=programme_week,
            seed=seed_for(household_id, week_start),
            trigger=trigger,
        ),
        household=c.HouseholdIn(
            household_type=household.household_type,
            parent_abroad=household.parent_abroad,
            timezone=household.timezone,
            observes_ramadan=household.observes_ramadan,
        ),
        child=child_in,
        members=member_inputs,
        routine_anchors=anchors,
        exceptions=[
            c.ExceptionIn(
                date_from=e.date_from,
                date_to=e.date_to,
                member_ref=refs.members.get(e.member_id) if e.member_id else None,
                kind=e.kind,
                availability_factor=e.availability_factor,
            )
            for e in exceptions_rows
            if e.member_id is None or e.member_id in refs.members
        ],
    )


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def now_week(clock: Clock, tz: str) -> date:
    local: datetime = clock.now().astimezone(ZoneInfo(tz))
    return monday_of(local.date())
