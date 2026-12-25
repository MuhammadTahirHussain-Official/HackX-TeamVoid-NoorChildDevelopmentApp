"""Plans (M8, M9): generation runs, acceptance, edits, proposals and the weekly cycle (§9.2, §11.6).

Nothing changes a family's plan on its own: a run writes a *proposed* plan and a guardian accepts it (D-19).
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.content.library import Library, library
from nour.core import audit
from nour.core.clock import Clock
from nour.core.policy import Action
from nour.core.ratelimit import RateLimiter
from nour.modules.child_profile.models import Child
from nour.modules.child_profile.service import ChildService
from nour.modules.household.models import Household, Member
from nour.modules.household.service import Ctx, problem
from nour.modules.identity.models import User
from nour.modules.memory.models import in_use, shape_input
from nour.modules.notifications.service import notify
from nour.modules.planner.input_builder import (
    LIVE,
    MissingInputs,
    build_planner_input,
    member_refs,
    monday_of,
)
from nour.modules.planner.models import (
    ActivityStat,
    Attempt,
    ChildLevel,
    ContentSwitch,
    MonthReview,
    Plan,
    PlanRun,
    PlanSlot,
    Proposal,
    TimeSuggestion,
)
from nour.modules.safety.models import Checkin, ReferralEvent, Wellbeing
from nour.planner_engine import adaptation
from nour.planner_engine.candidates import build_problem, most_a_day
from nour.planner_engine.checker import check
from nour.planner_engine.contract import PlannerInput, PlannerOutput, SlotOut
from nour.planner_engine.engine import make_plan

STALE = timedelta(minutes=3)
REUSE = timedelta(minutes=10)
WEEK = timedelta(days=7)
NOTICE_MIN = 15  # a new plan never starts sooner than this
PROPOSAL_LIFE = timedelta(days=7)
MOMENT = "routine_moment"
DAY_ADJUST = "DAY-ADJUST"


def conflict(code: str, title: str) -> Exception:
    return problem(409, code, title)


class PlanService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock, limiter: RateLimiter) -> None:
        self.s, self.settings, self.clock, self.limiter = session, settings, clock, limiter
        self.children = ChildService(session, settings, clock, limiter)

    @property
    def lib(self) -> Library:
        return library(self.settings.content_path, self.settings.allow_sample_content)

    async def disabled(self) -> frozenset[str]:
        return frozenset(await self.s.scalars(select(ContentSwitch.slug)))

    def today(self, household: Household) -> date:
        return self.clock.now().astimezone(ZoneInfo(household.timezone)).date()

    async def plan_ctx(self, plan_id: uuid.UUID, user: User, action: Action) -> tuple[Ctx, Child, Plan]:
        plan = await self.s.get(Plan, plan_id)
        if plan is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(plan.child_id, user, action)
        return ctx, child, plan

    async def live_plan(self, child_id: uuid.UUID, week: date, status: str = "active") -> Plan | None:
        found: Plan | None = await self.s.scalar(
            select(Plan).where(Plan.child_id == child_id, Plan.week_start == week, Plan.status == status)
        )
        return found

    async def slots(self, plan_id: uuid.UUID) -> list[PlanSlot]:
        rows = await self.s.scalars(
            select(PlanSlot)
            .where(PlanSlot.plan_id == plan_id)
            .order_by(PlanSlot.date, PlanSlot.start, PlanSlot.id)
        )
        return list(rows)

    # ------------------------------------------------------------------ generation
    async def request(
        self, child_id: uuid.UUID, household_id: uuid.UUID, week: date, trigger: str,
        by: uuid.UUID | None = None, light: bool = False,
    ) -> tuple[PlanRun, bool]:  # fmt: skip
        """One open run per child: asking twice returns the same run."""
        await self.s.execute(select(Child.id).where(Child.id == child_id).with_for_update())
        open_run = await self.s.scalar(
            select(PlanRun).where(PlanRun.child_id == child_id, PlanRun.status.in_(("queued", "running")))
        )
        if open_run is not None:
            return open_run, False
        run = PlanRun(
            child_id=child_id, household_id=household_id, week_start=week, trigger=trigger, requested_by=by,
            diagnostics={"light": light},
        )  # fmt: skip
        self.s.add(run)
        await self.s.flush()
        return run, True

    async def generate(self, child_id: uuid.UUID, user: User, light: bool | None, next_week: bool) -> PlanRun:
        ctx, child = await self.children.child_ctx(child_id, user, Action.PLAN_MANAGE)
        local = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))
        week = monday_of(local.date()) + (WEEK if next_week else timedelta(0))
        current = await self.live_plan(child.id, week)
        if current is None and not next_week and local.weekday() == 6 and local.hour >= 18:
            week += WEEK  # a first plan on Sunday evening: this week is over
            current = await self.live_plan(child.id, week)
        if light is None:
            light = current is not None and current.mode == "light"
        trigger = "onboarding" if current is None else "manual"
        run, _ = await self.request(child.id, ctx.household.id, week, trigger, user.id, light)
        await self.s.commit()
        return run

    async def execute(self, run_id: uuid.UUID) -> PlanRun | None:
        """Called by the worker. Safe to call twice: a finished or freshly started run is left alone."""
        now = self.clock.now()
        run = await self.s.scalar(
            select(PlanRun).where(PlanRun.id == run_id).with_for_update(skip_locked=True)
        )
        if run is None or run.status in ("succeeded", "failed"):
            return run
        if run.status == "running" and run.started_at and now - run.started_at < STALE:
            return run
        run.status, run.started_at = "running", now
        await self.s.commit()
        try:
            await self._execute(run, now)
        except MissingInputs as e:
            run.status, run.error_code, run.diagnostics = "failed", "missing_inputs", {"missing": e.missing}
        except Exception:
            await self.s.rollback()
            await self.s.execute(
                update(PlanRun)
                .where(PlanRun.id == run_id)
                .values(status="failed", error_code="internal", finished_at=now)
            )
            await self.s.commit()
            raise
        run.finished_at = self.clock.now()
        await self.s.commit()
        return run

    async def _execute(self, run: PlanRun, now: datetime) -> None:
        household = await self.s.get(Household, run.household_id)
        assert household is not None
        today = self.today(household)
        active = await self.live_plan(run.child_id, run.week_start)
        begin = run.week_start
        if (
            begin <= today
        ):  # mid-week: plan only what is left; today stays as it is when a plan is already running
            begin = today + timedelta(days=1 if active is not None else 0)
        from_day = (begin - run.week_start).days
        if from_day > 6:
            run.status, run.error_code = "failed", "week_over"
            return
        inp = await self.build_input(
            household, run.child_id, run.week_start, run.trigger, bool(run.diagnostics.get("light"))
        )
        if begin == today:
            local = now.astimezone(ZoneInfo(household.timezone))
            soon = local.hour * 60 + local.minute + NOTICE_MIN
            soon += -soon % 15
            first = f"{soon // 60:02d}:{soon % 60:02d}" if soon < 1440 else "24:00"
            inp = inp.model_copy(update={"meta": inp.meta.model_copy(update={"first_day_from": first})})
        digest = hashlib.sha256(
            f"{from_day}{inp.model_dump_json(exclude={'meta': {'run_id', 'trigger'}})}".encode()
        ).hexdigest()
        same = await self.s.scalar(
            select(PlanRun).where(
                PlanRun.child_id == run.child_id, PlanRun.input_hash == digest, PlanRun.status == "succeeded",
                PlanRun.finished_at >= now - REUSE,
            ).limit(1)
        )  # fmt: skip
        run.input_hash = digest
        if same is not None and same.plan_id is not None:
            previous = await self.s.get(Plan, same.plan_id)
            if previous is not None and previous.status in ("proposed", "active"):
                run.status, run.plan_id, run.result_status = "succeeded", previous.id, same.result_status
                return
        strategies: list[Mapping[str, Any]] = [s.model_dump() for s in self.lib.strategies.values()]
        out = await asyncio.to_thread(make_plan, inp, strategies, from_day=from_day)
        plan = await self._save(run, inp, out, begin)
        run.status, run.plan_id, run.result_status = "succeeded", plan.id, out.status
        run.diagnostics = {
            "objective": out.objective, "greedy_objective": out.greedy_objective, "gap_pct": out.gap_pct,
            "solve_ms": out.solve_ms, "checker_notes": out.checker_notes,
        }  # fmt: skip
        for m in await self.s.scalars(
            select(Member).where(Member.household_id == household.id, Member.status == "active")
        ):
            if m.is_guardian and m.user_id:
                notify(self.s, m.user_id, "plan_ready", link="/plan")

    async def build_input(
        self, household: Household, child_id: uuid.UUID, week: date, trigger: str, light: bool
    ) -> PlannerInput:
        first = await self.s.scalar(
            select(Plan.week_start).where(Plan.child_id == child_id).order_by(Plan.week_start).limit(1)
        )
        programme = min(12, (week - first).days // 7 + 1) if first and first <= week else 1
        inp = await build_planner_input(
            self.s, self.settings, self.clock, self.limiter, household.id, week, trigger, programme
        )
        refs = await member_refs(self.s, household.id)
        stats = list(await self.s.scalars(select(ActivityStat).where(ActivityStat.child_id == child_id)))
        levels = await self.s.scalars(select(ChildLevel).where(ChildLevel.child_id == child_id))
        last = await self.s.scalar(
            select(Plan).where(Plan.child_id == child_id, Plan.status.in_(("active", "archived", "superseded")))
            .order_by(Plan.week_start.desc(), Plan.created_at.desc()).limit(1)
        )  # fmt: skip
        taken = await self.s.scalars(
            select(TimeSuggestion).where(
                TimeSuggestion.child_id == child_id, TimeSuggestion.status == "accepted",
                TimeSuggestion.decided_at >= self.clock.now() - timedelta(weeks=8),
            )
        )  # fmt: skip
        agreed = await self.s.scalars(
            select(Proposal).where(
                Proposal.child_id == child_id, Proposal.status == "accepted", Proposal.rule_code == "LOAD-REDUCE",
                Proposal.decided_at >= self.clock.now() - timedelta(weeks=4),
            )
        )  # fmt: skip
        previous = None
        if last is not None:
            previous = {
                "slots": [
                    {
                        "dow": s.date.weekday(),
                        "start": s.start,
                        "member_refs": [refs[m] for m in s.member_ids if m in refs],
                    }
                    for s in await self.slots(last.id)
                    if s.slot_kind != MOMENT
                ]
            }
        per_day = self.lib.ruleset["sessions_per_day"]
        per_day = per_day | {"target": await self.daily_target(child_id)}
        raw = inp.model_dump()
        raw["meta"] |= {
            "ruleset_version": self.lib.ruleset["ruleset_version"],
            "catalogue_version": self.lib.version,
        }
        raw["household"]["mode"] = "light" if light else "normal"
        raw |= {
            "rules": self.lib.ruleset | {"sessions_per_day": per_day},
            "catalogue": self.lib.catalogue(await self.disabled()),
            "history": {
                "activity_stats": [
                    {"activity_id": x.activity_id, "alpha": x.alpha, "beta": x.beta,
                     "cooldown_until": x.cooldown_until.isoformat() if x.cooldown_until else None}
                    for x in stats
                ],
                "new_activities_this_week": sum(x.introduced_on >= week for x in stats),
                "levels": {x.ladder: x.level for x in levels},
            },
            "previous_week": previous,
            "accepted_suggestions": [
                {"member_ref": refs[t.member_id], "dow_mask": t.dow_mask, "start": t.start, "end": t.end}
                for t in taken if t.member_id in refs
            ],
            "accepted_proposals": [
                {"rule_code": p.rule_code, "payload": {**p.payload, "member_ref": refs[p.member_id]}}
                for p in agreed if p.member_id in refs
            ],
        }  # fmt: skip
        shape_input(raw, await in_use(self.s, child_id))
        return PlannerInput.model_validate(raw)

    async def _save(self, run: PlanRun, inp: PlannerInput, out: PlannerOutput, begin: date) -> Plan:
        ids = {ref: mid for mid, ref in (await member_refs(self.s, run.household_id)).items()}
        await self.s.execute(
            update(Plan).where(Plan.child_id == run.child_id, Plan.status == "proposed", Plan.week_start <= run.week_start)
            .values(status="superseded")
        )  # fmt: skip
        own = {"child_id": run.child_id, "household_id": run.household_id}
        plan = Plan(
            **own, week_start=run.week_start, starts_on=begin, programme_week=inp.meta.programme_week,
            mode="light" if inp.household.mode == "light" else "normal", ruleset_version=inp.meta.ruleset_version,
            time_short=out.time_short, minutes_by_member={str(ids[r]): v for r, v in out.minutes_by_member.items()},
        )  # fmt: skip
        self.s.add(plan)
        await self.s.flush()
        for s in out.slots:
            self.s.add(
                PlanSlot(
                    **own, plan_id=plan.id, date=s.date, start=s.start, minutes=s.minutes,
                    reserved_ticks=s.reserved_ticks, slot_kind=s.slot_kind, domain=s.domain,
                    activity_id=s.activity_id, level=s.level, member_ids=[ids[r] for r in s.member_refs],
                    alternatives=s.alternatives, reasons=s.reasons,
                )
            )  # fmt: skip
        for mo in out.routine_moments:
            self.s.add(
                PlanSlot(
                    **own, plan_id=plan.id, date=mo.date, start=mo.start, minutes=0, reserved_ticks=0, slot_kind=MOMENT,
                    domain=self.lib.strategies[mo.strategy_id].domain, anchor_type=mo.anchor_type,
                    activity_id=mo.strategy_id, member_ids=[ids[r] for r in mo.member_refs],
                    reasons=[{"code": "R_ROUTINE_CST"}],
                )
            )  # fmt: skip
        for t in out.suggestions:
            self.s.add(
                TimeSuggestion(
                    **own, plan_id=plan.id, member_id=ids[t.member_ref], code=t.code, dow_mask=t.dow_mask,
                    start=t.start, end=t.end, gain_sessions=t.gain_sessions,
                )
            )  # fmt: skip
        return plan

    async def run_status(self, run_id: uuid.UUID, user: User) -> PlanRun:
        run = await self.s.get(PlanRun, run_id)
        if run is None:
            raise problem(404, "not_found", "Not found")
        await self.children.child_ctx(run.child_id, user, Action.CHILD_READ)
        return run

    # ------------------------------------------------------------------ reading
    async def plans_for(self, child_id: uuid.UUID, user: User) -> dict[str, Any]:
        """This week's active plan, plus a waiting proposal for this or next week."""
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        week = monday_of(self.today(ctx.household))
        active = await self.live_plan(child.id, week)
        waiting = await self.s.scalar(
            select(Plan).where(Plan.child_id == child.id, Plan.status == "proposed", Plan.week_start >= week)
            .order_by(Plan.week_start).limit(1)
        )  # fmt: skip
        if not ctx.member.is_guardian:
            waiting = None
        run = await self.s.scalar(
            select(PlanRun).where(PlanRun.child_id == child.id).order_by(PlanRun.created_at.desc()).limit(1)
        )
        ideas = await self.proposals(child, ctx.member)
        return {
            "week_start": week.isoformat(),
            "active": await self.view(active, ctx.member, user.preferred_locale) if active else None,
            "proposed": await self.view(waiting, ctx.member, user.preferred_locale) if waiting else None,
            "run": self.run_out(run) if run else None,
            "proposals": [self.proposal_out(p, user.preferred_locale) for p in ideas],
            "month": await self.open_month(child.id, ctx.member),
        }

    def run_out(self, run: PlanRun) -> dict[str, Any]:
        return {
            "id": str(run.id), "status": run.status, "error_code": run.error_code,
            "missing": run.diagnostics.get("missing", []),
            "plan_id": str(run.plan_id) if run.plan_id else None, "poll_after_ms": 1500,
        }  # fmt: skip

    async def visible_members(self, me: Member) -> set[uuid.UUID]:
        """Whose sessions the caller may see in full: their own, and for guardians those of adults without an account."""
        out = {me.id}
        if me.is_guardian:
            rows = await self.s.scalars(select(Member).where(Member.household_id == me.household_id))
            out |= {m.id for m in rows if m.user_id is None or m.account_state != "active"}
        return out

    def slot_out(self, s: PlanSlot, full: bool, me: uuid.UUID, locale: str) -> dict[str, Any]:
        """Other adults' sessions show only who, when and the state (§9.2)."""
        out: dict[str, Any] = {
            "id": str(s.id), "date": s.date.isoformat(), "start": s.start, "minutes": s.minutes, "kind": s.slot_kind,
            "members": [str(m) for m in s.member_ids], "mine": me in s.member_ids, "full": full, "status": s.status,
            "version": s.row_version,
        }  # fmt: skip
        if not full:
            return out
        if s.slot_kind == MOMENT:
            st = self.lib.strategies[s.activity_id]
            title, text = st.get(locale)
            return out | {
                "domain": s.domain,
                "title": title,
                "text": text,
                "anchor": s.anchor_type,
                "reasons": s.reasons,
            }
        title, success = self.lib.activities[s.activity_id].get(locale)[:2]
        return out | {
            "domain": s.domain, "title": title, "success": success, "activity_id": s.activity_id, "level": s.level,
            "reasons": s.reasons, "skip_reason": s.skip_reason,
            "alternatives": [
                {"id": a, "title": self.lib.activities[a].get(locale)[0]} for a in s.alternatives if a in self.lib.activities
            ],
        }  # fmt: skip

    async def view(self, plan: Plan, me: Member, locale: str) -> dict[str, Any]:
        seen = await self.visible_members(me)
        ideas = await self.s.scalars(
            select(TimeSuggestion).where(TimeSuggestion.plan_id == plan.id, TimeSuggestion.status == "open")
        )
        slots = await self.slots(plan.id)
        # Counted from the week as it is now: sessions move to the other adult or are left out.
        minutes = {ref: {"solo": 0, "joint": 0} for ref in plan.minutes_by_member}
        for s in slots:
            if s.slot_kind != MOMENT and s.status not in ("skipped", "replaced"):
                for m in s.member_ids:
                    own = minutes.setdefault(str(m), {"solo": 0, "joint": 0})
                    own["joint" if len(s.member_ids) > 1 else "solo"] += s.minutes
        return {
            "id": str(plan.id), "status": plan.status, "week_start": plan.week_start.isoformat(),
            "starts_on": plan.starts_on.isoformat(), "programme_week": plan.programme_week, "mode": plan.mode,
            "time_short": plan.time_short, "paused": plan.paused_at is not None, "pause_reason": plan.pause_reason,
            "resume_on": plan.resume_on.isoformat() if plan.resume_on else None,
            "carried_forward": plan.carried_forward_from is not None, "version": plan.row_version, "sample": True,
            "minutes_by_member": minutes,
            "slots": [self.slot_out(s, bool(seen & set(s.member_ids)), me.id, locale) for s in slots],
            "suggestions": [
                {"id": str(i.id), "member_id": str(i.member_id), "code": i.code, "dow_mask": i.dow_mask, "start": i.start,
                 "end": i.end, "gain_sessions": i.gain_sessions}
                for i in ideas if i.member_id in seen
            ],
        }  # fmt: skip

    # ------------------------------------------------------------------ decisions
    async def accept(self, plan_id: uuid.UUID, user: User) -> dict[str, Any]:
        ctx, child, plan = await self.plan_ctx(plan_id, user, Action.PLAN_MANAGE)
        await self.s.refresh(plan, with_for_update=True)
        if plan.status == "active":
            return await self.view(plan, ctx.member, user.preferred_locale)
        if plan.status != "proposed":
            raise conflict("plan_changed", "This plan is no longer open. Please look at the newest one")
        old = await self.live_plan(child.id, plan.week_start)
        if old is not None:
            old.status = "superseded"
            await self.s.flush()
            # Days before the new plan begins, and anything already done, stay part of the week.
            for s in await self.slots(old.id):
                if s.date < plan.starts_on:
                    s.plan_id = plan.id
        plan.status, plan.accepted_by, plan.accepted_at = "active", user.id, self.clock.now()
        plan.row_version += 1
        await self._introduce(plan)
        audit.record(
            self.s,
            user.id,
            "plan.accept",
            ("plan", plan.id),
            {},
            household_id=ctx.household.id,
            child_id=child.id,
        )
        await self.s.commit()
        return await self.view(plan, ctx.member, user.preferred_locale)

    async def _introduce(self, plan: Plan) -> None:
        known = set(
            await self.s.scalars(
                select(ActivityStat.activity_id).where(ActivityStat.child_id == plan.child_id)
            )
        )
        for s in await self.slots(plan.id):
            if s.slot_kind != MOMENT and s.activity_id not in known:
                known.add(s.activity_id)
                self.s.add(
                    ActivityStat(
                        child_id=plan.child_id, activity_id=s.activity_id, introduced_on=plan.week_start
                    )
                )

    async def pause(
        self, plan_id: uuid.UUID, user: User, reason: str | None, resume_on: date | None
    ) -> dict[str, Any]:
        """Parents pause and resume; the app never does it by itself (D-23). `reason=None` resumes."""
        ctx, _, plan = await self.plan_ctx(plan_id, user, Action.PLAN_MANAGE)
        if plan.status != "active":
            raise conflict("plan_not_active", "Only the current plan can be paused")
        plan.paused_at = self.clock.now() if reason else None
        plan.pause_reason, plan.resume_on = reason, resume_on if reason else None
        plan.row_version += 1
        await self.s.commit()
        return await self.view(plan, ctx.member, user.preferred_locale)

    async def slot_ctx(
        self, slot_id: uuid.UUID, user: User, action: Action
    ) -> tuple[Ctx, Child, PlanSlot, Plan]:
        slot = await self.s.scalar(select(PlanSlot).where(PlanSlot.id == slot_id).with_for_update())
        if slot is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(slot.child_id, user, action)
        plan = await self.s.get(Plan, slot.plan_id)
        assert plan is not None
        return ctx, child, slot, plan

    async def edit_slot(
        self, slot_id: uuid.UUID, user: User, version: int | None, *, action: str,
        day: date | None = None, start: str | None = None, activity_id: str | None = None, skip_reason: str | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        ctx, child, slot, plan = await self.slot_ctx(slot_id, user, Action.CHILD_READ)
        if not ctx.member.is_guardian and ctx.member.id not in slot.member_ids:
            raise problem(403, "guardian_only", "Only the person leading can change this")
        if version is None:
            raise problem(428, "if_match_required", "Please reload and try again")
        if version != slot.row_version:
            raise problem(412, "version_conflict", "Someone else changed this. Please look again")
        if slot.status != "planned" or plan.status not in ("active", "proposed"):
            raise conflict("slot_closed", "This can no longer be changed")
        if action == "skip":  # never caught up later, never shamed (D-18)
            slot.status, slot.skip_reason = "skipped", skip_reason or "other"
        else:
            inp = await self.build_input(
                ctx.household, child.id, plan.week_start, "manual", plan.mode == "light"
            )
            refs = await member_refs(self.s, ctx.household.id)
            week = [s for s in await self.slots(plan.id) if s.slot_kind != MOMENT and s.status != "skipped"]
            before = set(check(inp, [self._as_slot(s, refs) for s in week]))
            if action == "swap":
                act = self.lib.activities.get(activity_id or "")
                if act is None or slot.slot_kind == MOMENT:
                    raise problem(422, "edit_not_possible", "That activity does not fit here")
                slot.activity_id, slot.level = act.slug, act.level
                if slot.domain not in (act.domain, *act.also):
                    slot.domain = act.domain
            else:
                slot.date, slot.start = day or slot.date, start or slot.start
                if not self.today(ctx.household) <= slot.date <= plan.week_start + timedelta(days=6):
                    await self.s.rollback()
                    raise problem(422, "edit_not_possible", "Please choose a day in this week")
            broken = set(check(inp, [self._as_slot(s, refs) for s in week])) - before
            if broken:
                await self.s.rollback()
                err = problem(422, "edit_not_possible", "That does not fit the day")
                err.extra["reasons"] = sorted({b.split(":")[0] for b in broken})
                raise err
            slot.source = "parent_edit"
        slot.row_version += 1
        await self.s.commit()
        return self.slot_out(slot, True, ctx.member.id, user.preferred_locale)

    @staticmethod
    def _as_slot(s: PlanSlot, refs: dict[uuid.UUID, str]) -> SlotOut:
        return SlotOut(
            date=s.date, start=s.start, minutes=s.minutes, reserved_ticks=s.reserved_ticks, slot_kind=s.slot_kind,
            domain=s.domain, member_refs=[refs[m] for m in s.member_ids if m in refs], activity_id=s.activity_id,
            level=s.level,
        )  # fmt: skip

    async def decide_suggestion(self, sid: uuid.UUID, user: User, accept: bool) -> PlanRun | None:
        row = await self.s.scalar(select(TimeSuggestion).where(TimeSuggestion.id == sid).with_for_update())
        if row is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(row.child_id, user, Action.CHILD_READ)
        if row.member_id not in await self.visible_members(ctx.member):
            raise problem(
                404, "not_found", "Not found"
            )  # nobody learns that another adult got an idea (D-07)
        if row.status != "open":
            raise conflict("already_decided", "This was already decided")
        row.status, row.decided_at = "accepted" if accept else "declined", self.clock.now()
        run = None
        if accept:
            plan = await self.s.get(Plan, row.plan_id)
            assert plan is not None
            run, _ = await self.request(
                child.id, ctx.household.id, plan.week_start, "suggestion_accepted", user.id
            )
        await self.s.commit()
        return run

    async def proposals(self, child: Child, me: Member) -> list[Proposal]:
        rows = await self.s.scalars(
            select(Proposal).where(
                Proposal.child_id == child.id, Proposal.status == "proposed", Proposal.expires_at > self.clock.now(),
                Proposal.rule_code != DAY_ADJUST,  # shown only where it was asked for
            ).order_by(Proposal.created_at)
        )  # fmt: skip
        return [p for p in rows if (p.member_id is None and me.is_guardian) or p.member_id == me.id]

    def proposal_out(self, p: Proposal, locale: str) -> dict[str, Any]:
        act = self.lib.activities.get(str(p.payload.get("activity_id", "")))
        return {
            "id": str(p.id), "rule_code": p.rule_code, "payload": p.payload, "title": act.get(locale)[0] if act else None,
            "expires_at": p.expires_at.isoformat(), "private": p.member_id is not None,
        }  # fmt: skip

    async def decide_proposal(self, pid: uuid.UUID, user: User, accept: bool) -> dict[str, Any]:
        p = await self.s.scalar(select(Proposal).where(Proposal.id == pid).with_for_update())
        if p is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(p.child_id, user, Action.CHILD_READ)
        if p.member_id is not None and p.member_id != ctx.member.id:
            raise problem(404, "not_found", "Not found")
        if p.member_id is None and not ctx.member.is_guardian:
            raise problem(403, "guardian_only", "Only a guardian can decide this")
        now = self.clock.now()
        if p.status != "proposed" or p.expires_at <= now:
            raise conflict("already_decided", "This idea is no longer open")
        p.status, p.decided_by, p.decided_at = "accepted" if accept else "rejected", user.id, now
        if accept:
            week = monday_of(self.today(ctx.household))
            if p.rule_code in ("AD-UP", "AD-DOWN"):
                await self.s.merge(
                    ChildLevel(child_id=child.id, ladder=p.payload["ladder"], level=p.payload["to"])
                )
            elif p.rule_code == "SW-1":
                stat = await self.s.get(ActivityStat, (child.id, p.payload["activity_id"]))
                if stat is not None:
                    stat.cooldown_until = week + timedelta(
                        days=int(self.lib.ruleset["adaptation"]["cooldown_days"])
                    )
            elif p.rule_code == "SWAP-SLOT":  # proposed in the assistant chat, confirmed here
                slot = await self.s.get(PlanSlot, uuid.UUID(p.payload["slot_id"]))
                if slot is not None and slot.status == "planned":
                    act = self.lib.activities[p.payload["activity_id"]]
                    slot.activity_id, slot.level, slot.source = act.slug, act.level, "assistant"
                    slot.row_version += 1
            elif p.rule_code == DAY_ADJUST:
                await self._apply_day(ctx, child, p)
            if p.rule_code in ("AD-UP", "AD-DOWN", "SW-1", "LOAD-REDUCE", "LIGHT-MODE"):
                waiting = await self.live_plan(child.id, week + WEEK, "proposed")
                await self.request(
                    child.id, ctx.household.id, week + WEEK if waiting else week, "proposal_accepted", user.id,
                    light=p.rule_code == "LIGHT-MODE",
                )  # fmt: skip
        await self.s.commit()
        return self.proposal_out(p, user.preferred_locale) | {"status": p.status}

    # ------------------------------------------------------------------ changes for today
    async def _apply_day(self, ctx: Ctx, child: Child, p: Proposal) -> None:
        """All changes or none. The day is checked again, because it may have moved on since the suggestion."""
        local = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))
        first = await self.s.get(PlanSlot, uuid.UUID(p.payload["changes"][0]["slot_id"]))
        plan = await self.s.get(Plan, first.plan_id) if first else None
        rows = {s.id: s for s in await self.slots(plan.id)} if plan and plan.status == "active" else {}
        week = [s for s in rows.values() if s.slot_kind != MOMENT and s.status != "skipped"]
        fresh = bool(plan and rows)
        if plan and rows:
            inp = await self.build_input(
                ctx.household, child.id, plan.week_start, "manual", plan.mode == "light"
            )
            refs = await member_refs(self.s, ctx.household.id)
            # Skipping is always allowed, so a thinner week is part of what the other changes are compared with.
            gone = {c["slot_id"] for c in p.payload["changes"] if c["kind"] == "skip"}
            before = set(check(inp, [self._as_slot(s, refs) for s in week]))
            before |= set(check(inp, [self._as_slot(s, refs) for s in week if str(s.id) not in gone]))
            for c in p.payload["changes"]:
                slot = rows.get(uuid.UUID(c["slot_id"]))
                if slot is None or slot.status != "planned" or slot.row_version != c["version"]:
                    fresh = False
                    break
                self.change_slot(slot, c)
                begins = c["kind"] in (
                    "later",
                    "other",
                )  # an easier one may replace what should just have started
                fresh = fresh and (not begins or slot.start > local.strftime("%H:%M"))
                slot.source = "day_adjust"
                slot.row_version += 1
            week = [s for s in week if s.status != "skipped"]
            fresh = fresh and not set(check(inp, [self._as_slot(s, refs) for s in week])) - before
        if not fresh:
            await self.s.rollback()
            raise conflict("plan_changed", "Today has changed. Please ask again")
        handed = {m for c in p.payload["changes"] if c["kind"] == "other" for m in c["members"]}
        for m in await self.s.scalars(select(Member).where(Member.id.in_([uuid.UUID(x) for x in handed]))):
            if m.user_id:
                notify(self.s, m.user_id, "day_changed", link="/today")

    def change_slot(self, slot: PlanSlot, c: Mapping[str, Any]) -> None:
        if c["kind"] == "skip":  # never caught up later, never shamed (D-18)
            slot.status, slot.skip_reason = "skipped", c["skip_reason"]
        elif c["kind"] == "later":
            slot.start = c["start"]
        elif c["kind"] == "other":
            slot.member_ids = [uuid.UUID(m) for m in c["members"]]
            slot.start = c.get("start", slot.start)
        else:
            act = self.lib.activities[c["activity_id"]]
            slot.activity_id, slot.level = act.slug, act.level
            if slot.domain not in (act.domain, *act.also):
                slot.domain = act.domain

    # ------------------------------------------------------------------ monthly question
    async def daily_target(self, child_id: uuid.UUID) -> int:
        """Activities a day the planner aims for: the first setting, or what the last month review agreed."""
        agreed = await self.s.scalar(
            select(MonthReview.target).where(MonthReview.child_id == child_id, MonthReview.status == "continued")
            .order_by(MonthReview.number.desc()).limit(1)
        )  # fmt: skip
        return int(agreed or self.lib.ruleset["sessions_per_day"]["target"])

    async def _ask_month(self, child: Child, household: Household, week: date) -> bool:
        rules = self.lib.ruleset["month_review"]
        first = await self.s.scalar(
            select(func.min(Plan.week_start)).where(Plan.child_id == child.id, Plan.accepted_at.is_not(None))
        )
        number = (week - first).days // 7 // int(rules["weeks"]) if first else 0
        newest = await self.s.scalar(
            select(func.max(MonthReview.number)).where(MonthReview.child_id == child.id)
        )
        if number <= (newest or 0):
            return False
        states = list(
            await self.s.scalars(
                select(PlanSlot.status).join(Plan, Plan.id == PlanSlot.plan_id).where(
                    PlanSlot.child_id == child.id, PlanSlot.slot_kind != MOMENT, PlanSlot.status != "replaced",
                    PlanSlot.date >= week - int(rules["weeks"]) * WEEK, PlanSlot.date < week,
                    Plan.status.in_(("active", "archived")), Plan.paused_at.is_(None),
                )
            )
        )  # fmt: skip
        done, before = sum(x in ("done", "partly_done") for x in states), await self.daily_target(child.id)
        await self.s.execute(  # an old question nobody answered is replaced by the new one
            delete(MonthReview).where(MonthReview.child_id == child.id, MonthReview.status == "open")
        )
        highest = int(self.lib.ruleset["sessions_per_day"]["max"])
        try:  # never promise more than the parents' own time allows
            fits = most_a_day(
                build_problem(await self.build_input(household, child.id, week, "month_review", False))
            )
            highest = max(before, min(highest, fits))
        except MissingInputs:
            highest = before
        self.s.add(
            MonthReview(
                child_id=child.id, household_id=household.id, number=number, planned=len(states), done=done,
                target_before=before, target=adaptation.next_target(done, len(states), before, highest, rules),
            )
        )  # fmt: skip
        for m in await self.s.scalars(
            select(Member).where(Member.household_id == household.id, Member.status == "active")
        ):
            if m.is_guardian and m.user_id:
                notify(self.s, m.user_id, "month_review", link="/plan")
        return True

    async def open_month(self, child_id: uuid.UUID, me: Member) -> dict[str, Any] | None:
        r = await self.s.scalar(
            select(MonthReview).where(MonthReview.child_id == child_id, MonthReview.status == "open")
        )
        if r is None or not me.is_guardian:
            return None
        return {"id": str(r.id), "done": r.done, "target": r.target, "target_before": r.target_before}

    async def decide_month(self, rid: uuid.UUID, user: User, go_on: bool) -> PlanRun | None:
        """Yes: a new plan from the last month's results, still only a proposal (D-19). No: the plan is paused."""
        r = await self.s.scalar(select(MonthReview).where(MonthReview.id == rid).with_for_update())
        if r is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(r.child_id, user, Action.PLAN_MANAGE)
        if r.status != "open":
            raise conflict("already_decided", "This was already decided")
        r.status, r.decided_by, r.decided_at = "continued" if go_on else "paused", user.id, self.clock.now()
        today = self.today(ctx.household)
        week, run = monday_of(today), None
        await self.s.flush()
        if go_on:
            ahead = today.weekday() == 6 or await self.live_plan(child.id, week + WEEK, "proposed")
            run, _ = await self.request(
                child.id, ctx.household.id, week + WEEK if ahead else week, "month_review", user.id
            )
        elif plan := await self.live_plan(child.id, week):
            plan.paused_at, plan.pause_reason, plan.resume_on = self.clock.now(), "break", None
            plan.row_version += 1
        audit.record(
            self.s, user.id, "month_review.decide", ("month_review", r.id), {"continue": go_on, "target": r.target},
            household_id=ctx.household.id, child_id=child.id,
        )  # fmt: skip
        await self.s.commit()
        return run

    # ------------------------------------------------------------------ weekly cycle
    async def cycle(self) -> int:
        """Hourly and safe to repeat: next week's proposal from Sunday 18:00 (or once every guardian has checked in),
        and Monday's carry-forward when nobody decided (IL-04)."""
        n = 0
        rows = await self.s.execute(
            select(Child, Household).join(Household, Household.id == Child.household_id)
            .where(Child.status == "active", Household.status == "active")
        )  # fmt: skip
        for child, household in rows.all():
            local = self.clock.now().astimezone(ZoneInfo(household.timezone))
            week = monday_of(local.date())
            current = await self.live_plan(child.id, week)
            if current is None:
                last = await self.live_plan(child.id, week - WEEK)
                if last is not None:
                    await self._carry_forward(last, week)
                    n += 1
                continue
            if current.resume_on and current.resume_on <= local.date():
                current.paused_at = current.pause_reason = current.resume_on = None
            if current.paused_at is None and await self._ask_month(child, household, week):
                n += 1
            late = local.weekday() == 6 and local.hour >= 18
            if not late and not (local.weekday() >= 4 and await self._all_checked_in(child, week)):
                continue
            done = await self.s.scalar(
                select(PlanRun.id).where(
                    PlanRun.child_id == child.id, PlanRun.week_start == week + WEEK, PlanRun.trigger == "weekly"
                ).limit(1)
            )  # fmt: skip
            if done is None:
                await self._propose(child, week)
                await self.request(
                    child.id, household.id, week + WEEK, "weekly", light=current.mode == "light"
                )
                n += 1
        await self.s.commit()
        return n

    async def _all_checked_in(self, child: Child, week: date) -> bool:
        guardians = [
            m.id
            for m in await self.s.scalars(select(Member).where(Member.household_id == child.household_id))
            if m.is_guardian and m.user_id is not None and m.status in LIVE
        ]
        since = datetime.combine(
            week + timedelta(days=4), datetime.min.time(), tzinfo=self.clock.now().tzinfo
        )
        done = set(
            await self.s.scalars(
                select(Checkin.submitted_by).where(
                    Checkin.child_id == child.id, Checkin.kind == "weekly", Checkin.submitted_at >= since
                )
            )
        )
        return bool(guardians) and set(guardians) <= done

    async def _carry_forward(self, last: Plan, week: date) -> None:
        last.status = "archived"
        own = {"child_id": last.child_id, "household_id": last.household_id}
        plan = Plan(
            **own, week_start=week, starts_on=week, programme_week=min(12, last.programme_week + 1), status="active",
            mode=last.mode, ruleset_version=last.ruleset_version, time_short=last.time_short,
            minutes_by_member=last.minutes_by_member, carried_forward_from=last.id,
            paused_at=last.paused_at, pause_reason=last.pause_reason, resume_on=last.resume_on,
        )  # fmt: skip
        self.s.add(plan)
        await self.s.flush()
        off = await self.disabled()
        for s in await self.slots(last.id):
            act = next((a for a in (s.activity_id, *s.alternatives) if a not in off), None)
            if act is None:
                continue
            self.s.add(
                PlanSlot(
                    **own, plan_id=plan.id, date=s.date + WEEK, start=s.start, minutes=s.minutes,
                    reserved_ticks=s.reserved_ticks, slot_kind=s.slot_kind, domain=s.domain, anchor_type=s.anchor_type,
                    activity_id=act, level=s.level, member_ids=s.member_ids, alternatives=s.alternatives, reasons=s.reasons,
                )
            )  # fmt: skip

    async def _propose(self, child: Child, week: date) -> None:
        rules = self.lib.ruleset["adaptation"]
        tries = list(
            await self.s.scalars(
                select(Attempt).where(
                    Attempt.child_id == child.id, Attempt.response != "did_not_happen", Attempt.date >= week - 3 * WEEK
                ).order_by(Attempt.occurred_at)
            )
        )  # fmt: skip
        levels = {
            x.ladder: x.level
            for x in await self.s.scalars(select(ChildLevel).where(ChildLevel.child_id == child.id))
        }
        seen = [
            adaptation.Tried(
                t.activity_id, a.ladder if (a := self.lib.activities.get(t.activity_id)) else None, t.level, t.response,
                t.success, frozenset(t.context),
            )
            for t in tries
        ]  # fmt: skip
        since = week - WEEK
        slots = list(
            await self.s.scalars(
                select(PlanSlot).join(Plan, Plan.id == PlanSlot.plan_id).where(
                    PlanSlot.child_id == child.id, PlanSlot.date >= since, PlanSlot.slot_kind != MOMENT,
                    Plan.status.in_(("active", "archived")),
                )
            )
        )  # fmt: skip
        weeks = len({monday_of(s.date) for s in slots})
        adults = []
        for m in await self.s.scalars(select(Member).where(Member.household_id == child.household_id)):
            if m.user_id is None or m.status != "active":
                continue
            mine = [s for s in slots if m.id in s.member_ids]
            stress = await self.s.scalar(
                select(Wellbeing.stress)
                .where(Wellbeing.member_id == m.id)
                .order_by(Wellbeing.week_start.desc())
                .limit(1)
            )
            cut = await self.s.scalar(
                select(Proposal.id).where(
                    Proposal.member_id == m.id, Proposal.rule_code == "LOAD-REDUCE",
                    Proposal.created_at >= self.clock.now() - timedelta(weeks=4),
                ).limit(1)
            )  # fmt: skip
            adults.append(
                adaptation.Adult(
                    str(m.id), len(mine), sum(s.status in ("done", "partly_done") for s in mine), weeks, stress,
                    cut is not None,
                )
            )  # fmt: skip
        for idea in adaptation.level_ideas(seen, levels, rules) + adaptation.load_ideas(adults, rules):
            self.s.add(
                Proposal(
                    child_id=child.id, household_id=child.household_id, rule_code=idea.rule_code, payload=idea.payload,
                    member_id=uuid.UUID(idea.member_id) if idea.member_id else None,
                    expires_at=self.clock.now() + PROPOSAL_LIFE,
                )
            )  # fmt: skip

    async def switch_off(self, slug: str, user: User, reason: str) -> int:
        """Kill switch: hide the item at once and put an approved alternative into sessions still to come."""
        if slug not in self.lib.activities and slug not in self.lib.strategies:
            raise problem(404, "not_found", "Not found")
        await self.s.merge(ContentSwitch(slug=slug, reason=reason, disabled_by=user.id))
        await self.s.flush()
        off = await self.disabled()
        n = 0
        for s in await self.s.scalars(
            select(PlanSlot).where(PlanSlot.activity_id == slug, PlanSlot.status == "planned")
        ):
            n += 1
            other = next((a for a in s.alternatives if a not in off), None)
            if other is None:
                s.status = "replaced"
            else:
                s.activity_id, s.level, s.source = other, self.lib.activities[other].level, "kill_switch"
            s.row_version += 1
        audit.record(self.s, user.id, "content.switch_off", ("content", None), {"slug": slug, "slots": n})
        await self.s.commit()
        return n

    async def open_referral(self, child_id: uuid.UUID) -> bool:
        return (
            await self.s.scalar(
                select(ReferralEvent.id).where(
                    ReferralEvent.child_id == child_id, ReferralEvent.status.in_(("new", "seen", "acknowledged"))
                ).limit(1)
            )
        ) is not None  # fmt: skip
