"""Today, session logging, progress and printable reports (M10–M12, §5.10–5.13)."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import escape
from typing import Any

from sqlalchemy import select

from nour.core import crypto
from nour.core.errors import ProblemError
from nour.core.policy import Action
from nour.modules.child_profile.models import Child
from nour.modules.household.models import Member
from nour.modules.household.service import Ctx, problem
from nour.modules.identity.models import User
from nour.modules.planner.input_builder import monday_of
from nour.modules.planner.models import ActivityStat, Attempt, Plan, PlanSlot
from nour.modules.planner.service import MOMENT, WEEK, PlanService
from nour.modules.safety import service as safety
from nour.modules.safety.models import Checkin, ScreenEstimate
from nour.modules.sessions import report_text
from nour.modules.sessions.schemas import SessionIn
from nour.planner_engine import adaptation
from nour.rules_engine.text_safety import LLM_OFF

LOG_WINDOW = timedelta(days=7)
EDIT_WINDOW = timedelta(hours=24)
STAGES = ((2, "discover"), (6, "connect"), (10, "communicate"), (99, "grow"))


class SessionService(PlanService):
    # ------------------------------------------------------------------ today
    async def today_view(self, child_id: uuid.UUID, user: User, days: int) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        today = self.today(ctx.household)
        me, locale = ctx.member, user.preferred_locale
        seen = await self.visible_members(me)
        out_days, used = [], set()
        paused: dict[str, Any] | None = None
        has_plan = False
        for n in range(days):
            day = today + timedelta(days=n)
            plan = await self.live_plan(child.id, monday_of(day))
            slots = []
            if plan is not None:
                has_plan = True
                if plan.paused_at is not None:
                    paused = {"plan_id": str(plan.id), "reason": plan.pause_reason}
                slots = [s for s in await self.slots(plan.id) if s.date == day and s.status != "replaced"]
            mine = [self.slot_out(s, True, me.id, locale) for s in slots if seen & set(s.member_ids)]
            used |= {s["activity_id"] for s in mine if "activity_id" in s}
            used |= {a["id"] for s in mine for a in s.get("alternatives", [])}
            out_days.append(
                {
                    "date": day.isoformat(),
                    "slots": mine,
                    "family_done": sum(s.status in ("done", "partly_done") for s in slots),
                    "family_planned": sum(s.slot_kind != MOMENT for s in slots),
                }
            )
        cards = []
        if me.is_guardian:
            for e in await safety.open_events(self.s, child.id):
                cards.append(safety.event_out(self.lib, e, child, locale, today))
        return {
            "child": {"id": str(child.id), "nickname": child.nickname, "avatar": child.avatar_code},
            "member_id": str(me.id), "has_plan": has_plan, "paused": paused, "cards": cards, "days": out_days,
            "activities": {a: self.activity_out(a, locale) for a in sorted(used)},
            "screen": await self.screen_goal(child, today),
            "month": await self.open_month(child.id, me),
            "version": self.lib.version,
        }  # fmt: skip

    def activity_out(self, slug: str, locale: str) -> dict[str, Any]:
        a = self.lib.activities[slug]
        title, success, *steps = a.get(locale)
        return {
            "id": slug, "title": title, "success": success, "steps": steps, "level": a.level, "domain": a.domain,
            "also": a.also, "ladder": a.ladder, "age": a.age, "minutes": a.min, "setting": a.setting,
            "materials": a.materials, "no_materials": a.no_materials, "interests": a.interests, "calm": a.calm,
            "participants": a.participants, "youtube": a.youtube, "sample": self.lib.review_status != "approved",
            "easier": self.lib.step(slug, -1), "harder": self.lib.step(slug, 1),
        }  # fmt: skip

    async def screen_goal(self, child: Child, today: date) -> dict[str, Any] | None:
        rows = list(
            await self.s.scalars(
                select(ScreenEstimate)
                .where(ScreenEstimate.child_id == child.id)
                .order_by(ScreenEstimate.week_start)
            )
        )
        snap = await self.children.current_snapshot(child.id)
        baseline = snap.screen_min_weekday if snap is not None else None
        if not baseline:
            return None
        plan = await self.live_plan(child.id, monday_of(today))
        months = self.children.child_out_age(child, today)
        target = adaptation.screen_target(baseline, months, plan.programme_week if plan else 1)
        return {"target": target, "last": rows[-1].minutes_per_day if rows else None, "baseline": baseline}

    # ------------------------------------------------------------------ logging
    async def log(self, child_id: uuid.UUID, user: User, data: SessionIn) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        result = await self._log(ctx, child, data)
        await self.s.commit()
        return result | {"cards": await self._note_cards(ctx, child, user, data)}

    async def sync(self, child_id: uuid.UUID, user: User, items: list[SessionIn]) -> list[dict[str, Any]]:
        """Offline events, oldest first; one bad item never blocks the others."""
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        out = []
        for data in sorted(items, key=lambda i: i.occurred_at):
            try:
                async with self.s.begin_nested():
                    row = await self._log(ctx, child, data)
                row["cards"] = await self._note_cards(ctx, child, user, data)
            except ProblemError as e:
                row = {"status": "rejected", "code": e.code, "cards": []}
            out.append({"client_event_id": str(data.client_event_id), **row})
        await self.s.commit()
        return out

    async def _note_cards(self, ctx: Ctx, child: Child, user: User, data: SessionIn) -> list[dict[str, Any]]:
        """Notes go through the same safety rules as chat, before anything else happens with them."""
        cards = []
        for m in safety.scan_text(self.settings, data.note or ""):
            if m.protocol == "forbidden":
                continue
            await safety.record_text_match(self.s, ctx.member, m, "feedback_note")
            key = m.key if m.protocol in LLM_OFF else "three_questions"
            topic = None if m.protocol in LLM_OFF else m.key
            cards.append(
                safety.card(
                    self.lib, key, user.preferred_locale, child.nickname, self.clock.now().date(), topic=topic
                )
            )
        await self.s.commit()
        return cards[:1]

    async def _log(self, ctx: Ctx, child: Child, data: SessionIn) -> dict[str, Any]:
        today = self.today(ctx.household)
        if not today - LOG_WINDOW <= data.date <= today:
            raise problem(422, "bad_date", "Only the last seven days can be logged")
        old = await self.s.scalar(
            select(Attempt).where(
                Attempt.household_id == ctx.household.id, Attempt.client_event_id == data.client_event_id
            )
        )
        if old is not None:
            return {"status": "duplicate", "id": str(old.id)}
        seen = await self.visible_members(ctx.member)
        slot: PlanSlot | None = None
        if data.slot_id is not None:
            slot = await self.s.scalar(select(PlanSlot).where(PlanSlot.id == data.slot_id).with_for_update())
            if slot is None or slot.child_id != child.id:
                raise problem(404, "not_found", "Not found")
            if not seen & set(slot.member_ids):
                raise problem(403, "not_your_session", "Only the person leading can log this")
        act = self.lib.activities.get(data.activity_id)
        moment = self.lib.strategies.get(data.activity_id)
        if act is None and moment is None:
            raise problem(422, "unknown_activity", "That activity is not in the library")
        leads = list(slot.member_ids) if slot else [data.led_by or ctx.member.id]
        if not seen & set(leads):
            raise problem(403, "not_your_session", "Only the person leading can log this")
        row = None
        if slot is not None:
            row = await self.s.scalar(select(Attempt).where(Attempt.slot_id == slot.id))
            late = row is not None and self.clock.now() - row.created_at > EDIT_WINDOW
            if row is not None and (late or row.logged_by != ctx.member.id):
                return {"status": "duplicate", "id": str(row.id)}  # the other parent was faster, or too late
        if row is None:
            row = Attempt(child_id=child.id, household_id=ctx.household.id, created_at=self.clock.now())
            self.s.add(row)
        row.client_event_id, row.slot_id, row.logged_by = data.client_event_id, data.slot_id, ctx.member.id
        row.activity_id, row.date, row.led_by = data.activity_id, data.date, leads
        row.domain = slot.domain if slot else act.domain if act else moment.domain if moment else "ENG"
        row.level = act.level if act else 1
        row.minutes = slot.minutes if slot else data.minutes or 0
        row.response, row.ease, row.success = data.response, data.ease, data.success
        row.tags, row.context, row.skip_reason = [*data.tags], [*data.context], data.skip_reason
        row.occurred_at = data.occurred_at
        await self.s.flush()
        if data.note:
            blob = crypto.encrypt(
                crypto.data_key(self.settings), data.note.encode(), f"attempt:{row.id}:note"
            )
            row.enc_note = blob
        if slot is not None:
            slot.status = {"did_not_happen": "skipped", "partly_engaged": "partly_done"}.get(
                data.response, "done"
            )
            slot.skip_reason = data.skip_reason if data.response == "did_not_happen" else None
            slot.row_version += 1
        if act is not None:
            await self._learn(child.id, act.slug, today)
        return {"status": "applied", "id": str(row.id), "suggest_help": data.response == "not_engaged"}

    async def _learn(self, child_id: uuid.UUID, slug: str, today: date) -> None:
        """Recomputed from all attempts, so the order in which offline events arrive does not matter."""
        rows = await self.s.scalars(
            select(Attempt).where(
                Attempt.child_id == child_id,
                Attempt.activity_id == slug,
                Attempt.response != "did_not_happen",
            )
        )
        tries = [
            adaptation.Tried(slug, None, r.level, r.response, r.success, frozenset(r.context)) for r in rows
        ]
        stat = await self.s.get(ActivityStat, (child_id, slug))
        if stat is None:
            stat = ActivityStat(child_id=child_id, activity_id=slug, introduced_on=monday_of(today))
            self.s.add(stat)
        stat.alpha, stat.beta = adaptation.beta(tries)
        stat.last_used_on = today

    # ------------------------------------------------------------------ progress
    async def progress(self, child_id: uuid.UUID, user: User) -> dict[str, Any]:
        """Practice facts only: no scores, no comparison with other children or between adults (§14.2)."""
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        today = self.today(ctx.household)
        since = monday_of(today) - 7 * WEEK
        tries = await self._tries(child.id, since)
        planned: Counter[date] = Counter()
        paused: set[date] = set()
        plans = list(
            await self.s.scalars(
                select(Plan).where(
                    Plan.child_id == child.id, Plan.week_start >= since, Plan.status.in_(("active", "archived"))
                ).order_by(Plan.week_start)
            )
        )  # fmt: skip
        for p in plans:
            if p.paused_at is not None:
                paused.add(p.week_start)
            for s in await self.slots(p.id):
                planned[p.week_start] += s.slot_kind != MOMENT and s.date <= today
        screen = {
            e.week_start: e.minutes_per_day
            for e in await self.s.scalars(select(ScreenEstimate).where(ScreenEstimate.child_id == child.id))
        }
        weeks = []
        for n in range(8):
            w = since + n * WEEK
            mine = [t for t in tries if monday_of(t.date) == w]
            weeks.append(
                {
                    "week_start": w.isoformat(), "planned": planned[w], "done": sum(t.minutes > 0 for t in mine),
                    "minutes": sum(t.minutes for t in mine), "moments": sum(t.minutes == 0 for t in mine),
                    "good": sum(t.response == "engaged" for t in mine), "paused": w in paused, "screen": screen.get(w),
                }
            )  # fmt: skip
        domains = Counter(t.domain for t in tries)
        minutes: defaultdict[str, int] = defaultdict(int)
        for t in tries:
            for m in t.led_by:
                minutes[str(m)] += t.minutes
        tags = Counter(x for t in tries for x in t.tags)
        week_no = plans[-1].programme_week if plans else 1
        stage = next(name for limit, name in STAGES if week_no <= limit)
        return {
            "weeks": weeks, "domains": dict(domains), "minutes_by_member": dict(minutes),
            "observed": dict(tags.most_common(6)), "programme_week": week_no, "stage": stage if plans else "discover",
            "total_moments": len(tries), "days_practised": len({t.date for t in tries}),
            "screen_goal": await self.screen_goal(child, today),
            "skills": await self._skills(child),
        }  # fmt: skip

    async def _tries(self, child_id: uuid.UUID, since: date) -> list[Attempt]:
        rows = await self.s.scalars(
            select(Attempt).where(
                Attempt.child_id == child_id, Attempt.date >= since, Attempt.response != "did_not_happen"
            ).order_by(Attempt.occurred_at)
        )  # fmt: skip
        return list(rows)

    async def _skills(self, child: Child) -> dict[str, list[str]]:
        row = await self.s.scalar(
            select(Checkin).where(Checkin.child_id == child.id, Checkin.kind == "milestones")
            .order_by(Checkin.submitted_at.desc()).limit(1)
        )  # fmt: skip
        answers = row.answers if row else {}
        return {
            "now": [k for k, v in answers.items() if k.startswith("m") and v == "yes"],
            "next": [k for k, v in answers.items() if k.startswith("m") and v == "not_yet"],
        }

    # ------------------------------------------------------------------ printable pages (D-39)
    async def doctor_report(self, child_id: uuid.UUID, user: User, locale: str) -> str:
        """Guardians only. No chat content, no adult's private answers, no interpretation."""
        _, child = await self.children.child_ctx(child_id, user, Action.CHILD_WRITE)
        t = report_text.TEXT[locale]
        data = await self.progress(child_id, user)
        today = self.clock.now().date()
        snap = await self.children.current_snapshot(child.id)
        items = {i["code"]: i[locale] for b in self.lib.checkins["milestones"] for i in b["items"]}

        def bullets(rows: list[str]) -> str:
            return (
                "<ul>" + "".join(f"<li>{escape(r)}</li>" for r in rows) + "</ul>"
                if rows
                else f"<p>{t['none']}</p>"
            )

        cards = [
            safety.event_out(self.lib, e, child, locale, today)["title"]
            for e in await safety.open_events(self.s, child.id)
        ]
        done = sum(w["done"] + w["moments"] for w in data["weeks"])
        months = self.children.child_out_age(child, today)
        body = [
            f"<p><b>{t['child']}:</b> {escape(child.nickname)} · {t['age']}: {months // 12}:{months % 12:02d}</p>",
            f"<h2>{t['raised']}</h2>" + bullets(cards),
            f"<h2>{t['now']}</h2>" + bullets([items[c] for c in data["skills"]["now"] if c in items]),
            f"<h2>{t['next']}</h2>" + bullets([items[c] for c in data["skills"]["next"] if c in items]),
            f"<h2>{t['practice']}</h2><p>{t['times']}: {done} · {t['days']}: {data['days_practised']}</p>",
            bullets([f"{t['domain'][d]}: {n}" for d, n in sorted(data["domains"].items())]),
        ]
        if snap is not None and snap.screen_min_weekday is not None:
            body.append(f"<p>{t['screen']}: {snap.screen_min_weekday}</p>")
        body.append(f"<h2>{t['questions']}</h2><div class='lines'></div>")
        return report_text.page(t["title"], "".join(body), locale, today.isoformat())

    async def week_sheet(self, plan_id: uuid.UUID, user: User, locale: str) -> str:
        ctx, child, plan = await self.plan_ctx(plan_id, user, Action.CHILD_READ)
        t = report_text.TEXT[locale]
        names = {m.id: m.display_name for m in await self._household(ctx.household.id)}
        view = await self.view(plan, ctx.member, locale)
        rows = []
        for n in range(7):
            day = plan.week_start + timedelta(days=n)
            cells = []
            for s in view["slots"]:
                if s["date"] == day.isoformat() and s["full"]:
                    who = ", ".join(names.get(uuid.UUID(m), "") for m in s["members"])
                    cells.append(
                        f"<li><b><bdi>{s['start']}</bdi></b> {escape(s['title'])} <small>{escape(who)}</small> ☐</li>"
                    )
            rows.append(
                f"<section><h2>{t['week'][n]} <bdi>{day:%d/%m}</bdi></h2><ul>{''.join(cells)}</ul></section>"
            )
        return report_text.page(
            f"{t['sheet']} — {child.nickname}", "".join(rows), locale, plan.week_start.isoformat()
        )

    async def _household(self, household_id: uuid.UUID) -> list[Member]:
        return list(await self.s.scalars(select(Member).where(Member.household_id == household_id)))

    def now_iso(self) -> datetime:
        return self.clock.now()
