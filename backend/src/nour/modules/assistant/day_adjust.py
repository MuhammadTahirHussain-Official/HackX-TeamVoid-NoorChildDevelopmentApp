"""Daily Adjust Agent: a parent says what changed today and gets one suggestion for the rest of the day.

Order: fixed safety rules, then code works out what is possible, then a model (or fixed rules) picks from exactly that.
Nothing changes until the adult says yes (D-19), and the parent's words are never stored.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import update

from nour.ai.agent import AgentFailed, run_agent
from nour.ai.gateway import DataClass
from nour.core.policy import Action
from nour.core.ratelimit import Limit
from nour.modules.admin_review.config import current as current_config
from nour.modules.assistant.service import AssistantService, prompt
from nour.modules.child_profile.models import Child
from nour.modules.household.service import Ctx
from nour.modules.identity.models import User
from nour.modules.planner.input_builder import MissingInputs, member_refs, monday_of
from nour.modules.planner.models import PlanSlot, Proposal
from nour.modules.planner.service import DAY_ADJUST, MOMENT
from nour.modules.safety import service as safety
from nour.planner_engine.checker import check
from nour.planner_engine.contract import SlotOut
from nour.rules_engine.text_safety import LLM_OFF

PER_DAY = Limit("day_adjust", 8, timedelta(hours=24))
LATER = (60, 120, 240)  # minutes after the planned start: a real change, not a quarter of an hour
STARTED = 120  # guests often come just when an activity should begin: it can still be changed this long
NOTICE_MIN = 15  # a new start time leaves the adult at least this long
# Used when no model can be reached. Order matters: a sick child always comes first.
REASONS = (
    ("child_unwell", ("skip",), r"\b(sick|ill|fever|unwell|bimar|beemar|bukhar|tabiyat)\b|بیمار|بخار|طبیعت"),
    ("guests", ("later", "other", "skip"), r"\b(guests?|visitors?|mehmaan|mehman)\b|مہمان"),
    ("i_was_tired", ("easier", "other", "skip"), r"\b(tired|exhausted|thak\w*|headache)\b|تھک"),
    ("child_not_in_mood", ("easier", "later", "skip"), r"\b(cranky|crying|upset|mood|ro raha|ro rahi|zid)\b|رو رہ|ضد|موڈ"),
    ("no_time", ("later", "other", "easier", "skip"),
     r"\b(late|busy|work|office|meeting|time|electricity|light|bijli|waqt|kaam|masroof|der|travel\w*|safar)\b|وقت|کام|مصروف|دیر|سفر|بجلی"),
)  # fmt: skip


@dataclass
class Choice:
    """One activity that is still open today, with the changes that would keep every planning rule."""

    slot: PlanSlot
    options: dict[str, dict[str, Any]] = field(default_factory=dict)


class DayAdjustService(AssistantService):
    async def suggest_day(self, child_id: uuid.UUID, user: User, text: str) -> dict[str, Any]:
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        matches = safety.scan_text(self.settings, text)
        for m in matches:
            if m.protocol != "forbidden":
                await safety.record_text_match(self.s, ctx.member, m, "day_adjust")
        cards = list(dict.fromkeys(m.key for m in matches if m.protocol in LLM_OFF))
        if cards:  # D-27: approved card only, no model and no plan talk
            await self.s.commit()
            today, lang = self.today(ctx.household), user.preferred_locale
            shown = [safety.card(self.lib, k, lang, child.nickname, today) for k in cards]
            return {"status": "card", "cards": shown}
        self.limiter.hit(PER_DAY, str(user.id))  # after the safety rules: a limit never hides a safety card
        sign = next((m.key for m in matches if m.protocol == "development"), None)
        reason, wanted = self._reason(text)
        choices = await self._choices(ctx, child, reason)
        picks, by = await self._pick(ctx, child, user, text, choices, wanted)
        picks = await self._fit_together(ctx, child, choices, picks)
        proposal = await self._offer_day(ctx, child, choices, picks, by) if picks else None
        self._log_runs(self.clock.now())
        await self.s.commit()
        out: dict[str, Any] = {"status": "ready" if proposal else "nothing", "sign": sign, "by": by}
        if proposal:
            out |= {
                "proposal_id": str(proposal.id),
                "changes": self._shown(choices, picks, user.preferred_locale),
                "others_checked": ctx.member.is_guardian
                and len(await member_refs(self.s, ctx.household.id)) > 1,
            }
        return out

    @staticmethod
    def _reason(text: str) -> tuple[str, tuple[str, ...]]:
        for code, wanted, pattern in REASONS:
            if re.search(pattern, text, re.I):
                return code, wanted
        return "other", ()

    # ------------------------------------------------------------------ what is possible
    async def _choices(self, ctx: Ctx, child: Child, reason: str) -> dict[str, Choice]:
        """Only sessions this adult may see in full; other adults are known only as free or not free (D-07)."""
        now = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))
        plan = await self.live_plan(child.id, monday_of(now.date()))
        if plan is None or plan.paused_at is not None:
            return {}
        week = [s for s in await self.slots(plan.id) if s.slot_kind != MOMENT and s.status != "skipped"]
        seen = await self.visible_members(ctx.member)
        clock_now = now.strftime("%H:%M")
        since = (now - timedelta(minutes=min(STARTED, now.hour * 60 + now.minute))).strftime("%H:%M")
        mine = [
            s for s in week
            if s.date == now.date() and s.status == "planned" and s.start >= since and seen & set(s.member_ids)
            and s.activity_id in self.lib.activities
        ]  # fmt: skip
        try:
            inp = await self.build_input(
                ctx.household, child.id, plan.week_start, "manual", plan.mode == "light"
            )
        except MissingInputs:  # answers or routines were taken back since the plan was made
            return {}
        refs = await member_refs(self.s, ctx.household.id)
        ids = {ref: mid for mid, ref in refs.items()}
        solid = {s.id: self._as_slot(s, refs) for s in week}
        before = set(check(inp, list(solid.values())))
        off = await self.disabled()

        def fits(slot: PlanSlot, **change: Any) -> bool:
            trial = solid | {slot.id: solid[slot.id].model_copy(update=change)}
            return not set(check(inp, list(trial.values()))) - before

        soonest = now + timedelta(minutes=NOTICE_MIN)
        first = soonest.hour * 60 + soonest.minute if soonest.date() == now.date() else 24 * 60
        out: dict[str, Choice] = {}
        for n, slot in enumerate(mine, 1):
            found: list[dict[str, Any]] = []
            start = int(slot.start[:2]) * 60 + int(slot.start[3:])
            for gap in LATER:
                for minute in range(max(first + (-first) % 15, start + gap), 24 * 60, 15):
                    move = {"kind": "later", "start": f"{minute // 60:02d}:{minute % 60:02d}"}
                    if move in found:
                        break
                    if fits(slot, start=move["start"]):
                        found.append(move)
                        break
            easier = self.lib.step(slot.activity_id, -1)
            if easier and easier not in off:
                act = self.lib.activities[easier]
                domain = slot.domain if slot.domain in (act.domain, *act.also) else act.domain
                if fits(slot, activity_id=easier, level=act.level, domain=domain):
                    found.append({"kind": "easier", "activity_id": easier})
            if ctx.member.is_guardian and len(slot.member_ids) == 1:
                # The same hour if the other adult is free then, else the nearest time today when they are.
                times = sorted(range(first + (-first) % 15, 24 * 60, 15), key=lambda m: abs(m - start))
                hours = [
                    *([slot.start] if slot.start > clock_now else []),
                    *(f"{m // 60:02d}:{m % 60:02d}" for m in times if m != start),
                ]
                others = [(ref, mid) for ref, mid in ids.items() if mid not in slot.member_ids]
                hand = next(
                    ((mid, at) for at in hours for ref, mid in others if fits(slot, member_refs=[ref], start=at)), None
                )  # fmt: skip
                if hand:
                    move = {"start": hand[1]} if hand[1] != slot.start else {}
                    found.append({"kind": "other", "members": [str(hand[0])], **move})
            found.append({"kind": "skip", "skip_reason": reason})
            out[f"S{n}"] = Choice(slot, {f"O{i}": o for i, o in enumerate(found, 1)})
        return out

    # ------------------------------------------------------------------ choosing
    async def _pick(
        self,
        ctx: Ctx,
        child: Child,
        user: User,
        text: str,
        choices: dict[str, Choice],
        wanted: tuple[str, ...],
    ) -> tuple[dict[str, str], str]:
        if not choices:
            return {}, "rules"
        consents = await self.children.hh.granted_consents(ctx.household.id, user.id)
        config = await current_config(self.s)
        # A sick child rests: that is a fixed rule, never a model's choice.
        if wanted != ("skip",) and "ai_assistant" in consents and config["assistant.enabled"] is True:
            try:
                return await self._ask_model(ctx, child, text, choices, bool(wanted)), "ai"
            except AgentFailed:
                pass
        picks = {}
        for key, c in choices.items():
            kinds = {o["kind"]: oid for oid, o in reversed(c.options.items())}  # the first of a kind wins
            best = next((kinds[k] for k in wanted if k in kinds), None)
            if best:
                picks[key] = best
        return picks, "rules"

    async def _ask_model(
        self, ctx: Ctx, child: Child, text: str, choices: dict[str, Choice], needed: bool
    ) -> dict[str, str]:
        now = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))

        def title(slug: str | None) -> str:
            return self.lib.activities[slug].get("en")[0] if slug else ""

        def words(o: dict[str, Any]) -> str:
            return {
                "later": f"move to {o.get('start')}", "easier": f"easier activity: {title(o.get('activity_id'))}",
                "other": f"another adult at home, who is free at {o.get('start', 'that time')}", "skip": "skip it today",
            }[str(o["kind"])]  # fmt: skip

        def options(asked: str) -> dict[str, dict[str, str]]:
            keys = [k for k in choices if k in asked.replace(",", " ").split()] or list(choices)
            return {k: {oid: words(o) for oid, o in choices[k].options.items()} for k in keys}

        def finish(reply: dict[str, Any]) -> dict[str, str]:
            picks = {c["slot"]: c["option"] for c in reply["changes"]}
            if any(k not in choices or o not in choices[k].options for k, o in picks.items()):
                raise ValueError("use only the slots and options shown")
            if needed and not picks:
                raise ValueError(
                    "the parent gave a reason: look at the options and choose the smallest change that helps"
                )
            return picks

        lines = "\n".join(
            f"{k}: {c.slot.start}, {c.slot.minutes} min, {title(c.slot.activity_id)}"
            for k, c in choices.items()
        )
        data_class: DataClass = "pilot_real" if ctx.household.data_mode == "pilot_real" else "fictional"
        return await run_agent(
            self.gateway, "day_adjust", prompt("day_adjust", NOW=now.strftime("%H:%M"), SLOTS=lines), text,
            {"options": options}, finish, data_class=data_class, scrubber=await self._scrubber(child), log=self.runs,
            check=prompt("day_adjust_check", OPTIONS=json.dumps(options(""))),
        )  # fmt: skip

    async def _fit_together(
        self, ctx: Ctx, child: Child, choices: dict[str, Choice], picks: dict[str, str]
    ) -> dict[str, str]:
        """Two changes can each be fine and still clash. The later one then becomes a skip."""
        if len(picks) < 2:
            return picks
        slot = next(iter(choices.values())).slot
        plan = await self.live_plan(child.id, monday_of(slot.date))
        assert plan is not None
        inp = await self.build_input(ctx.household, child.id, plan.week_start, "manual", plan.mode == "light")
        refs = await member_refs(self.s, ctx.household.id)
        week = {
            s.id: self._as_slot(s, refs)
            for s in await self.slots(plan.id)
            if s.slot_kind != MOMENT and s.status != "skipped"
        }
        before, out = set(check(inp, list(week.values()))), {}
        # Skips first: they are always allowed, and the other changes are compared with the thinner week.
        for key, oid in sorted(picks.items(), key=lambda p: choices[p[0]].options[p[1]]["kind"] != "skip"):
            c = choices[key]
            changed = self._after(c.slot, week[c.slot.id], c.options[oid], refs)
            if changed is not None and set(check(inp, list((week | {c.slot.id: changed}).values()))) - before:
                changed = None
                oid = next(i for i, o in c.options.items() if o["kind"] == "skip")
            if changed is None:
                del week[c.slot.id]
                before |= set(check(inp, list(week.values())))
            else:
                week[c.slot.id] = changed
            out[key] = oid
        return out

    def _after(
        self, slot: PlanSlot, now: SlotOut, o: dict[str, Any], refs: dict[uuid.UUID, str]
    ) -> SlotOut | None:
        if o["kind"] == "skip":
            return None
        if o["kind"] == "later":
            return now.model_copy(update={"start": o["start"]})
        if o["kind"] == "other":
            who = [refs[uuid.UUID(m)] for m in o["members"]]
            return now.model_copy(update={"member_refs": who, "start": o.get("start", now.start)})
        act = self.lib.activities[o["activity_id"]]
        domain = slot.domain if slot.domain in (act.domain, *act.also) else act.domain
        return now.model_copy(update={"activity_id": act.slug, "level": act.level, "domain": domain})

    # ------------------------------------------------------------------ the suggestion
    async def _offer_day(
        self, ctx: Ctx, child: Child, choices: dict[str, Choice], picks: dict[str, str], by: str
    ) -> Proposal:
        """One open suggestion per adult, valid until midnight. It holds codes only, not what the parent wrote."""
        await self.s.execute(
            update(Proposal).where(Proposal.member_id == ctx.member.id, Proposal.rule_code == DAY_ADJUST,
                                   Proposal.status == "proposed").values(status="replaced")
        )  # fmt: skip
        local = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        changes = [
            {
                "slot_id": str(choices[k].slot.id),
                "version": choices[k].slot.row_version,
                **choices[k].options[o],
            }
            for k, o in picks.items()
        ]
        p = Proposal(
            id=uuid.uuid4(), child_id=child.id, household_id=child.household_id, rule_code=DAY_ADJUST,
            payload={"changes": changes, "by": by}, member_id=ctx.member.id, expires_at=midnight,
        )  # fmt: skip
        self.s.add(p)
        return p

    def _shown(self, choices: dict[str, Choice], picks: dict[str, str], locale: str) -> list[dict[str, Any]]:
        out = []
        for key, oid in picks.items():
            c = choices[key]
            o = c.options[oid]
            new = self.lib.activities[o["activity_id"]].get(locale)[0] if "activity_id" in o else None
            out.append(
                {
                    "kind": o["kind"], "title": self.lib.activities[c.slot.activity_id].get(locale)[0], "at": c.slot.start,
                    "start": o.get("start"), "new_title": new, "member": (o.get("members") or [None])[0],
                }
            )  # fmt: skip
        return out
