"""Routines and availability (M4, §4.5, §5.4, §17.3).

Each adult owns their routine; nobody else sees block types or details (D-07, FR-RTN-08). A guardian may enter an
estimated routine only for a proxy guardian placeholder (D-05) or an offline caregiver (D-04). Once the proxy joins,
they see the estimate once, confirm or edit it, and from then on it is private to them.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core import audit
from nour.core.clock import Clock
from nour.core.policy import Action
from nour.core.ratelimit import RateLimiter
from nour.modules.household.models import Household, Member
from nour.modules.household.service import Ctx, HouseholdService, problem
from nour.modules.identity.models import User
from nour.modules.planner import triggers
from nour.modules.routines.availability import Block, DayAvailability, Exception_, blocks_for, member_day
from nour.modules.routines.blocks import FREE_KINDS, BlockError, NormBlock, RawBlock, normalise
from nour.modules.routines.grid import (
    DAY,
    Interval,
    complement,
    fmt,
    intersect,
    merge,
    parse_hhmm,
    split_midnight,
    subtract,
)
from nour.modules.routines.models import CHILD_CAN_JOIN, AvailabilityWindow, CalendarException, RoutineProfile
from nour.modules.routines.schemas import (
    BlockIn,
    BlockOut,
    ExceptionIn,
    ExceptionOut,
    FreeBusyOut,
    MemberDay,
    RoutineIn,
    RoutineOut,
    RoutineProfileIn,
    Segment,
)

LIVE = ("active", "removal_pending")
MAX_FREE_BUSY_DAYS = 14


def _t(value: str) -> time:
    return time.fromisoformat(value)


def _s(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value else None


def iso_week_dates(week: str) -> tuple[date, date]:
    try:
        year, wk = week.split("-W")
        monday = date.fromisocalendar(int(year), int(wk), 1)
    except ValueError as exc:
        raise problem(422, "invalid_week", "Use a week like YYYY-Www") from exc
    return monday, monday + timedelta(days=6)


class RoutineService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock, limiter: RateLimiter) -> None:
        self.s = session
        self.settings = settings
        self.clock = clock
        self.hh = HouseholdService(session, settings, clock, limiter)

    def now(self) -> datetime:
        return self.clock.now()

    def today(self, household: Household) -> date:
        return self.now().astimezone(ZoneInfo(household.timezone)).date()

    # ---------------------------------------------------------------- reading
    async def _profile(self, member_id: uuid.UUID) -> RoutineProfile | None:
        return await self.s.get(RoutineProfile, member_id)

    async def _windows(self, member_id: uuid.UUID) -> list[AvailabilityWindow]:
        rows = await self.s.scalars(
            select(AvailabilityWindow)
            .where(AvailabilityWindow.member_id == member_id)
            .order_by(
                AvailabilityWindow.effective_from.nulls_first(),
                AvailabilityWindow.day_scope,
                AvailabilityWindow.day_of_week,
                AvailabilityWindow.start_min,
            )
        )
        return list(rows)

    @staticmethod
    def _block_out(w: AvailabilityWindow) -> BlockOut:
        return BlockOut(
            day_scope=w.day_scope,
            day_of_week=w.day_of_week,
            start=fmt(w.start_min),
            end=fmt(w.end_min),
            kind=w.kind,
            can_include_child=w.can_include_child,
            energy=w.energy,
        )

    async def _routine_out(self, member: Member, *, today: date) -> RoutineOut:
        prof = await self._profile(member.id)
        if prof is None:
            return RoutineOut(member_id=member.id, exists=False)
        windows = await self._windows(member.id)
        overrides: dict[str, list[BlockOut]] = {}
        for w in windows:
            if w.effective_from is not None and (w.effective_to or w.effective_from) >= today:
                iso = w.effective_from.isocalendar()
                week = overrides.setdefault(f"{iso.year}-W{iso.week:02d}", [])
                if w.effective_to is not None and w.effective_to > w.effective_from:
                    continue  # after-midnight part: shown as the end time of the block it belongs to
                out = self._block_out(w)
                spill = next(
                    (
                        x
                        for x in windows
                        if x.effective_from == w.effective_from
                        and x.effective_to is not None
                        and x.effective_to > w.effective_from
                        and x.kind == w.kind
                    ),
                    None,
                )
                if w.end_min == DAY and spill is not None:
                    out.end = fmt(spill.end_min)
                week.append(out)
        return RoutineOut(
            member_id=member.id,
            exists=True,
            source=prof.source,
            needs_confirmation=prof.source == "estimated_by_other" and prof.confirmed_by_member_at is None,
            row_version=prof.row_version,
            profile=RoutineProfileIn(
                employment=prof.employment,
                wake_time=_s(prof.wake_time) or "07:00",
                sleep_time=_s(prof.sleep_time) or "23:00",
                weekend_wake_time=_s(prof.weekend_wake_time),
                weekend_sleep_time=_s(prof.weekend_sleep_time),
                realistic_child_minutes_per_day=prof.realistic_child_minutes_per_day,
                leisure_screen_min_per_day=prof.leisure_screen_min_per_day,
                preferred_activity_types=list(prof.preferred_activity_types),
                max_sessions_per_day_override=prof.max_sessions_per_day_override,
            ),
            blocks=[self._block_out(w) for w in windows if w.effective_from is None],
            overrides=overrides,
        )

    async def get_my_routine(self, household_id: uuid.UUID, user: User) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_OWN)
        return await self._routine_out(ctx.member, today=self.today(ctx.household))

    async def _estimable(self, ctx: Ctx, member_id: uuid.UUID) -> Member:
        target = await self.s.get(Member, member_id)
        if (
            target is None
            or target.household_id != ctx.household.id
            or target.status not in LIVE
            or target.account_state not in ("proxy", "offline")
        ):
            # someone with their own account: their routine is private (D-07) -> hidden
            raise problem(404, "not_found", "Not found")
        return target

    async def get_member_routine(
        self, household_id: uuid.UUID, member_id: uuid.UUID, user: User
    ) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_ESTIMATE)
        target = await self._estimable(ctx, member_id)
        return await self._routine_out(target, today=self.today(ctx.household))

    # ---------------------------------------------------------------- writing
    @staticmethod
    def normalise_blocks(blocks: Sequence[BlockIn], *, cyclic: bool = True) -> list[NormBlock]:
        raw = []
        for i, b in enumerate(blocks):
            if b.can_include_child and b.kind not in CHILD_CAN_JOIN:
                raise problem(
                    422, "child_cannot_join_kind", f"Block {i}: the child can only join chores or trips"
                )
            if b.energy and b.kind != "free":
                raise problem(422, "energy_only_for_free", f"Block {i}: energy is only for free time")
            raw.append(
                RawBlock(b.start, b.end, b.kind, b.day_scope, b.day_of_week, b.can_include_child, b.energy)
            )
        try:
            return normalise(raw, cyclic=cyclic)
        except BlockError as exc:
            raise problem(422, f"block_{exc.code}", "These times do not fit together") from exc

    @staticmethod
    def _check_profile(p: RoutineProfileIn) -> None:
        for wake, sleep in ((p.wake_time, p.sleep_time), (p.weekend_wake_time, p.weekend_sleep_time)):
            if wake is not None and sleep is not None and wake == sleep:
                raise problem(422, "sleep_required", "Wake-up and sleep times cannot be the same")
        if (p.weekend_wake_time is None) != (p.weekend_sleep_time is None):
            raise problem(422, "weekend_times_pair", "Give both weekend times or neither")

    async def _write(
        self,
        ctx: Ctx,
        target: Member,
        body: RoutineIn,
        *,
        source: str,
        if_match: int | None,
    ) -> RoutineOut:
        self._check_profile(body.profile)
        norm = self.normalise_blocks(body.blocks)
        prof = await self._profile(target.id)
        if prof is not None and if_match is not None and if_match != prof.row_version:
            raise problem(412, "version_conflict", "This routine changed; reload and try again")
        p = body.profile
        if prof is None:
            prof = RoutineProfile(
                member_id=target.id,
                household_id=target.household_id,
                wake_time=_t(p.wake_time),
                sleep_time=_t(p.sleep_time),
                updated_at=self.now(),
                row_version=0,
            )
            self.s.add(prof)
        prof.employment = p.employment
        prof.wake_time = _t(p.wake_time)
        prof.sleep_time = _t(p.sleep_time)
        prof.weekend_wake_time = _t(p.weekend_wake_time) if p.weekend_wake_time else None
        prof.weekend_sleep_time = _t(p.weekend_sleep_time) if p.weekend_sleep_time else None
        prof.realistic_child_minutes_per_day = p.realistic_child_minutes_per_day
        prof.leisure_screen_min_per_day = p.leisure_screen_min_per_day
        prof.preferred_activity_types = list(p.preferred_activity_types)
        prof.max_sessions_per_day_override = p.max_sessions_per_day_override
        prof.source = source
        prof.estimated_by = ctx.member.id if source == "estimated_by_other" else None
        prof.confirmed_by_member_at = self.now() if source == "self" else None
        prof.updated_at = self.now()
        prof.row_version = (prof.row_version or 0) + 1
        await self.s.execute(
            delete(AvailabilityWindow).where(
                AvailabilityWindow.member_id == target.id, AvailabilityWindow.effective_from.is_(None)
            )
        )
        for n in norm:
            self.s.add(self._window(target, n, source))
        await self.s.flush()
        audit.record(
            self.s,
            ctx.user.id,
            "routine.update" if source == "self" else "routine.estimate",
            ("member", target.id),
            {"blocks": len(norm)},  # never the block types (private)
            household_id=target.household_id,
        )
        await triggers.replan_on_change(self.s, target.household_id, "availability_changed")
        await self.s.commit()
        return await self._routine_out(target, today=self.today(ctx.household))

    @staticmethod
    def _window(
        target: Member, n: NormBlock, source: str, eff: tuple[date, date] | None = None
    ) -> AvailabilityWindow:
        return AvailabilityWindow(
            member_id=target.id,
            household_id=target.household_id,
            day_scope=n.day_scope,
            day_of_week=n.day_of_week,
            start_min=n.start_min,
            end_min=n.end_min,
            kind=n.kind,
            can_include_child=n.can_include_child,
            energy=n.energy,
            effective_from=eff[0] if eff else None,
            effective_to=eff[1] if eff else None,
            source=source,
        )

    async def put_my_routine(
        self, household_id: uuid.UUID, user: User, body: RoutineIn, if_match: int | None
    ) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_OWN)
        return await self._write(ctx, ctx.member, body, source="self", if_match=if_match)

    async def confirm_my_routine(self, household_id: uuid.UUID, user: User) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_OWN)
        prof = await self._profile(ctx.member.id)
        if prof is None:
            raise problem(404, "not_found", "Not found")
        prof.source = "self"
        prof.confirmed_by_member_at = self.now()
        prof.estimated_by = None
        prof.row_version += 1
        audit.record(self.s, user.id, "routine.confirm", ("member", ctx.member.id), household_id=household_id)
        await self.s.commit()
        return await self._routine_out(ctx.member, today=self.today(ctx.household))

    async def put_member_routine(
        self, household_id: uuid.UUID, member_id: uuid.UUID, user: User, body: RoutineIn, if_match: int | None
    ) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_ESTIMATE)
        target = await self._estimable(ctx, member_id)
        return await self._write(ctx, target, body, source="estimated_by_other", if_match=if_match)

    async def put_week(
        self, household_id: uuid.UUID, user: User, week: str, blocks: Sequence[BlockIn]
    ) -> RoutineOut:
        """ "This week is different": these blocks replace the template on the dates they name (FR-RTN-02/06)."""
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_OWN)
        monday, sunday = iso_week_dates(week)
        if sunday < self.today(ctx.household):
            raise problem(422, "week_in_past", "That week is over")
        if any(b.day_scope != "dow" for b in blocks):
            raise problem(422, "override_needs_days", "Choose the days of this week")
        norm = self.normalise_blocks(blocks, cyclic=False)
        await self._clear_week(ctx.member.id, monday, sunday)
        for n in norm:
            assert n.day_of_week is not None
            if n.spill:  # keep the day the block started on, so clearing the week also clears it
                started = monday + timedelta(days=(n.day_of_week - 1) % 7)
                eff = (started, started + timedelta(days=1))
            else:
                started = monday + timedelta(days=n.day_of_week)
                eff = (started, started)
            self.s.add(self._window(ctx.member, n, "self", eff))
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "routine.week_override",
            ("member", ctx.member.id),
            {"week": week},
            household_id=household_id,
        )
        await triggers.replan_on_change(self.s, household_id, "availability_changed")
        await self.s.commit()
        return await self._routine_out(ctx.member, today=self.today(ctx.household))

    async def delete_week(self, household_id: uuid.UUID, user: User, week: str) -> RoutineOut:
        ctx = await self.hh.context(household_id, user, Action.ROUTINE_OWN)
        monday, sunday = iso_week_dates(week)
        await self._clear_week(ctx.member.id, monday, sunday)
        audit.record(
            self.s,
            user.id,
            "routine.week_reset",
            ("member", ctx.member.id),
            {"week": week},
            household_id=household_id,
        )
        await triggers.replan_on_change(self.s, household_id, "availability_changed")
        await self.s.commit()
        return await self._routine_out(ctx.member, today=self.today(ctx.household))

    async def _clear_week(self, member_id: uuid.UUID, monday: date, sunday: date) -> None:
        await self.s.execute(
            delete(AvailabilityWindow).where(
                AvailabilityWindow.member_id == member_id,
                AvailabilityWindow.effective_from.between(monday, sunday),
            )
        )

    # ---------------------------------------------------------------- availability
    async def member_blocks(self, member_id: uuid.UUID) -> tuple[RoutineProfile | None, list[Block]]:
        prof = await self._profile(member_id)
        if prof is None:
            return None, []
        blocks = [
            Block(
                w.start_min,
                w.end_min,
                w.kind,
                w.day_scope,
                w.day_of_week,
                w.can_include_child,
                w.energy,
                w.effective_from,
                w.effective_to,
            )
            for w in await self._windows(member_id)
        ]
        return prof, blocks

    @staticmethod
    def sleep_blocks(prof: RoutineProfile) -> list[Block]:
        out: list[Block] = []
        pairs = [("weekday", prof.wake_time, prof.sleep_time)]
        pairs.append(
            ("weekend", prof.weekend_wake_time or prof.wake_time, prof.weekend_sleep_time or prof.sleep_time)
        )
        for scope, wake, sleep in pairs:
            w, sl = wake.hour * 60 + wake.minute, sleep.hour * 60 + sleep.minute
            for s, e in split_midnight(sl, w):
                out.append(Block(s, e, "sleep", scope))
        return out

    async def member_exceptions(self, household_id: uuid.UUID, member_id: uuid.UUID) -> list[Exception_]:
        rows = await self.s.scalars(
            select(CalendarException).where(
                CalendarException.household_id == household_id,
                or_(CalendarException.member_id == member_id, CalendarException.member_id.is_(None)),
            )
        )
        return [Exception_(r.date_from, r.date_to, r.availability_factor) for r in rows]

    async def day_for(self, member: Member, day: date) -> DayAvailability | None:
        prof, blocks = await self.member_blocks(member.id)
        if prof is None:
            return None
        exceptions = await self.member_exceptions(member.household_id, member.id)
        return self.compute_day(prof, blocks, day, exceptions)

    def compute_day(
        self, prof: RoutineProfile, blocks: list[Block], day: date, exceptions: Sequence[Exception_]
    ) -> DayAvailability:
        # Overrides replace the template blocks; sleep comes from the profile and always applies.
        result = member_day([*blocks], day, exceptions)
        sleep = member_day(self.sleep_blocks(prof), day)
        busy = sorted(result.busy + sleep.busy)
        merged = merge(busy)
        free = complement(merged)
        return DayAvailability(
            day,
            merged,
            free,
            subtract(result.flexible, sleep.busy)
            if free
            else [],  # busy for sessions, but the child can join
            intersect(result.already_with_child, free),
            result.leisure_screen,
            {k: v for k, v in result.energy.items() if intersect([k], free)},
        )

    async def free_busy(self, household_id: uuid.UUID, user: User, start: date, end: date) -> FreeBusyOut:
        ctx = await self.hh.context(household_id, user, Action.FREE_BUSY_READ)
        if end < start or (end - start).days >= MAX_FREE_BUSY_DAYS:
            raise problem(422, "invalid_range", "Choose up to 14 days")
        members = list(
            await self.s.scalars(
                select(Member).where(Member.household_id == household_id, Member.status.in_(LIVE))
            )
        )
        if not ctx.member.is_guardian:
            members = [m for m in members if m.id == ctx.member.id]  # caregivers: only their own
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        me_free: dict[date, list[Interval]] = {}
        my_day_cache: dict[date, DayAvailability | None] = {}
        for d in days:
            mine = await self.day_for(ctx.member, d)
            my_day_cache[d] = mine
            me_free[d] = mine.free if mine is not None else []
        out: list[MemberDay] = []
        for m in members:
            prof = await self._profile(m.id)
            if prof is None:
                continue
            for d in days:
                own = m.id == ctx.member.id
                av = my_day_cache[d] if own else await self.day_for(m, d)
                assert av is not None
                out.append(
                    MemberDay(
                        member_id=m.id,
                        display_name=m.display_name,
                        date=d,
                        own=own,
                        estimated=prof.source == "estimated_by_other",
                        segments=await self._segments(m, av, me_free[d], own=own, day=d),
                    )
                )
        return FreeBusyOut(days=out)

    async def _segments(
        self, member: Member, av: DayAvailability, my_free: list[Interval], *, own: bool, day: date
    ) -> list[Segment]:
        segs: list[Segment] = []
        if own:
            _, blocks = await self.member_blocks(member.id)
            kinds = [(b.start, b.end, b.kind) for b in blocks_for(blocks, day)]
            rest = list(av.busy)
            for bs, be, kind in kinds:  # adjacent blocks keep their own kind
                if kind in FREE_KINDS:
                    continue
                for s, e in intersect(rest, [(bs, be)]):
                    segs.append(Segment(start=fmt(s), end=fmt(e), available=False, kind=kind))
                rest = subtract(rest, [(bs, be)])
            for s, e in rest:
                segs.append(Segment(start=fmt(s), end=fmt(e), available=False, kind="sleep"))
            for s, e in av.free:
                segs.append(Segment(start=fmt(s), end=fmt(e), available=True, kind="free"))
        else:
            for s, e in av.busy:
                segs.append(Segment(start=fmt(s), end=fmt(e), available=False))
            for s, e in av.free:
                joint = intersect([(s, e)], my_free)
                cursor = s
                for js, je in joint:
                    if js > cursor:
                        segs.append(Segment(start=fmt(cursor), end=fmt(js), available=True))
                    segs.append(Segment(start=fmt(js), end=fmt(je), available=True, joint_possible=True))
                    cursor = je
                if cursor < e:
                    segs.append(Segment(start=fmt(cursor), end=fmt(e), available=True))
        segs.sort(key=lambda x: parse_hhmm(x.start))
        return segs

    # ---------------------------------------------------------------- calendar exceptions
    async def list_exceptions(self, household_id: uuid.UUID, user: User) -> list[ExceptionOut]:
        ctx = await self.hh.context(household_id, user, Action.FREE_BUSY_READ)
        rows = await self.s.scalars(
            select(CalendarException)
            .where(CalendarException.household_id == household_id)
            .order_by(CalendarException.date_from)
        )
        visible = [r for r in rows if ctx.member.is_guardian or r.member_id in (None, ctx.member.id)]
        return [_exc_out(r) for r in visible]

    async def create_exception(self, household_id: uuid.UUID, user: User, body: ExceptionIn) -> ExceptionOut:
        ctx = await self.hh.context(household_id, user, Action.CALENDAR_WRITE)
        if body.date_to < body.date_from or (body.date_to - body.date_from).days > 60:
            raise problem(422, "invalid_range", "Choose up to 60 days")
        if body.member_id is None or body.member_id != ctx.member.id:
            # household-wide or someone else's: guardians only, and only for live members
            if not ctx.member.is_guardian:
                raise problem(403, "guardian_only", "Only a parent can do this")
            if body.member_id is not None:
                target = await self.s.get(Member, body.member_id)
                if target is None or target.household_id != household_id or target.status not in LIVE:
                    raise problem(422, "unknown_member", "Unknown family member")
        row = CalendarException(
            household_id=household_id,
            member_id=body.member_id,
            date_from=body.date_from,
            date_to=body.date_to,
            kind=body.kind,
            availability_factor=body.availability_factor,
            plan_mode=body.plan_mode,
            created_by=user.id,
            created_at=self.now(),
        )
        self.s.add(row)
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "calendar.exception_add",
            ("calendar_exception", row.id),
            household_id=household_id,
        )
        await triggers.replan_on_change(self.s, household_id, "availability_changed")
        await self.s.commit()
        return _exc_out(row)

    async def delete_exception(self, household_id: uuid.UUID, exception_id: uuid.UUID, user: User) -> None:
        ctx = await self.hh.context(household_id, user, Action.CALENDAR_WRITE)
        row = await self.s.get(CalendarException, exception_id)
        if row is None or row.household_id != household_id:
            raise problem(404, "not_found", "Not found")
        if not ctx.member.is_guardian and row.member_id != ctx.member.id:
            raise problem(403, "guardian_only", "Only a parent can do this")
        await self.s.delete(row)
        audit.record(
            self.s,
            user.id,
            "calendar.exception_remove",
            ("calendar_exception", row.id),
            household_id=household_id,
        )
        await triggers.replan_on_change(self.s, household_id, "availability_changed")
        await self.s.commit()


def _exc_out(r: CalendarException) -> ExceptionOut:
    return ExceptionOut(
        id=r.id,
        date_from=r.date_from,
        date_to=r.date_to,
        kind=r.kind,
        member_id=r.member_id,
        availability_factor=r.availability_factor,
        plan_mode=r.plan_mode,
        created_at=r.created_at,
    )
