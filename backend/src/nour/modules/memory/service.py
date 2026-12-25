"""The monthly look back. Only a model on our own computer may read it; fixed rules do the counting."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select

from nour.ai.gateway import AllProvidersDown, DataClass
from nour.core.placeholders import Scrubber
from nour.core.policy import Action
from nour.modules.assistant.models import ChatMessage, Conversation
from nour.modules.assistant.service import AssistantService, prompt
from nour.modules.child_profile.models import Child, ProfileAnswer
from nour.modules.household.models import Household, Member
from nour.modules.household.service import problem
from nour.modules.identity.models import User
from nour.modules.memory.models import LIKES, NEEDS, TIMES, ChildNote
from nour.modules.planner.models import Attempt, MonthReview
from nour.modules.safety import service as safety
from nour.modules.safety.models import DailyLog
from nour.rules_engine.text_safety import LLM_OFF

PURPOSE = "month_insight"
MONTH = timedelta(days=28)
WAIT = timedelta(days=7)  # an older question is not analysed any more
MIN_TRIES = 5
BATCH_CHARS, BATCHES, MESSAGE_CHARS = 3000, 4, 400
NEED_OF = {"COM": "talking", "RDG": "talking", "PLY": "playing_with_others", "ENG": "playing_with_others",
           "REG": "behaviour", "DLS": "independence"}  # fmt: skip
# Answers from "About your child" that point at something to practise. Everyday topics only: health and safety answers
# belong to the fixed referral rules, private and written answers are never read here.
HINTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "D.word_count_band": ("talking", ("lt10",)),
    "D.understands_simple_instructions": ("talking", ("rarely",)),
    "E.shared_enjoyment": ("playing_with_others", ("rarely",)),
    "E.imitation": ("playing_with_others", ("rarely",)),
    "E.interest_in_children": ("playing_with_others", ("rarely",)),
    "C.background_tv": ("screen_time", ("gt3h",)),
    "G.sleep_concern": ("sleep", ("a_lot",)),
    "G.screen_before_sleep": ("sleep", ("yes",)),
    "H.self_feeding": ("eating", ("no",)),
    "H.food_selectivity": ("eating", ("strong",)),
    "H.fed_with_screen": ("eating", ("yes",)),
    "J.toilet_training": ("toilet", ("started",)),
    "J.daily_living_level": ("independence", ("1",)),
}
AT_LEAST = {"G.night_wakings": ("sleep", 3), "I.meltdowns_per_week": ("behaviour", 7)}


def hints(answers: Iterable[tuple[str, Any]]) -> Counter[str]:
    """How many questions point at each need. A question counts once, also when both parents say the same."""
    found = set()
    for code, value in answers:
        if code in HINTS and str(value) in HINTS[code][1]:
            found.add((code, HINTS[code][0]))
        if code in AT_LEAST and isinstance(value, int | float) and value >= AT_LEAST[code][1]:
            found.add((code, AT_LEAST[code][0]))
    return Counter(need for _, need in found)


def _share(good: Counter[str], total: Counter[str], key: str) -> float:
    return good[key] / total[key]


class Facts:
    """Counts of one month. No names, no notes, no words."""

    def __init__(
        self, tries: list[tuple[str, tuple[str, ...], int, str]], logs: list[DailyLog], asked: list[str],
        profile: Counter[str] | None = None,
    ) -> None:  # fmt: skip
        """`tries` holds (domain, interests of the activity, local hour, response)."""
        self.n = len(tries)
        self.good_all = sum(t[3] == "engaged" for t in tries)
        self.domain, self.hard = Counter[str](), Counter[str]()
        self.tag, self.tag_good = Counter[str](), Counter[str]()
        self.time, self.time_good = Counter[str](), Counter[str]()
        for domain, tags, hour, response in tries:
            good = response == "engaged"
            self.domain[domain] += 1
            self.hard[domain] += response in ("not_engaged", "did_not_happen")
            self.tag.update(tags)
            self.tag_good.update(tags if good else ())
            part = next((p for p, (a, b) in TIMES.items() if int(a[:2]) <= hour < int(b[:2])), None)
            if part:
                self.time[part] += 1
                self.time_good[part] += good
        self.nights = sum(x.sleep_quality is not None for x in logs)
        self.poor = sum(x.sleep_quality == "poor" for x in logs)
        self.days = sum(x.meltdowns is not None for x in logs)
        self.upset = sum(x.meltdowns in ("2-3", "4+") for x in logs)
        self.asked = [a for a in asked if a in NEEDS]
        self.profile = profile or Counter[str]()

    def needs(self) -> list[str]:
        """Possible main needs, the strongest first. Every one has something behind it."""
        score: defaultdict[str, float] = defaultdict(float, {a: 1.0 for a in self.asked})
        for (
            need,
            n,
        ) in self.profile.items():  # never more than a direct wish; what really happened counts most
            score[need] += min(1.0, n / 2)
        for d, n in self.domain.items():
            if n >= 3 and self.hard[d] and d in NEED_OF:
                score[NEED_OF[d]] += 2 * _share(self.hard, self.domain, d)
        if self.nights >= 5 and self.poor * 2 >= self.nights:
            score["sleep"] += 2 * self.poor / self.nights
        if self.days >= 5 and self.upset * 2 >= self.days:
            score["behaviour"] += 2 * self.upset / self.days
        return sorted(score, key=lambda k: (-score[k], k))

    def likes(self) -> str | None:
        found = [t for t in LIKES if self.tag[t] >= 3 and _share(self.tag_good, self.tag, t) >= 0.6]
        return max(found, key=lambda t: (_share(self.tag_good, self.tag, t), self.tag[t]), default=None)

    def best_time(self) -> str | None:
        """Only a time that is clearly better than the whole month."""
        bar = max(0.6, self.good_all / self.n + 0.1) if self.n else 1
        found = [t for t in TIMES if self.time[t] >= 4 and _share(self.time_good, self.time, t) >= bar]
        return max(found, key=lambda t: _share(self.time_good, self.time, t), default=None)

    def text(self) -> str:
        lines = [f"parents asked for help with: {', '.join(self.asked) or 'nothing'}"]
        lines += [
            f"{NEED_OF[d]}: {n} activities, {self.hard[d]} did not go well"
            for d, n in sorted(self.domain.items()) if d in NEED_OF
        ]  # fmt: skip
        lines += [f"{k}: {n} answers about the child point to this" for k, n in sorted(self.profile.items())]
        if self.nights:
            lines.append(f"sleep: poor on {self.poor} of {self.nights} days")
        if self.days:
            lines.append(f"behaviour: several upsets on {self.upset} of {self.days} days")
        return "\n".join(lines)


def batches(texts: list[str]) -> list[list[str]]:
    """Newest messages first; each part fits the small context of a local model."""
    out: list[list[str]] = []
    size = BATCH_CHARS
    for t in texts:
        if size + len(t) > BATCH_CHARS:
            if len(out) == BATCHES:
                break
            out.append([])
            size = 0
        out[-1].append(t)
        size += len(t)
    return out


def _proved(numbers: Any, n: int) -> bool:
    return isinstance(numbers, list) and any(type(x) is int and 1 <= x <= n for x in numbers)


class MemoryService(AssistantService):
    # ------------------------------------------------------------------ the analysis
    async def due(self) -> list[uuid.UUID]:
        rows = await self.s.scalars(
            select(MonthReview.id)
            .where(MonthReview.analysed_at.is_(None), MonthReview.created_at > self.clock.now() - WAIT)
            .order_by(MonthReview.created_at)
        )
        return list(rows)

    async def analyse(self, review_id: uuid.UUID) -> int:
        """Looks at one finished month and leaves short notes that the next plans use. Returns how many are new."""
        review = await self.s.get(MonthReview, review_id)
        child = await self.s.get(Child, review.child_id) if review else None
        if review is None or child is None or child.status != "active" or review.analysed_at is not None:
            return 0
        household = await self.s.get(Household, child.household_id)
        assert household is not None
        today = self.today(household)
        data_class: DataClass = "pilot_real" if household.data_mode == "pilot_real" else "fictional"
        scrubber = await self._scrubber(child)
        facts = await self._facts(child, household, today)
        readers = {m.id: m for m in await self._willing(household.id)}
        chats = {mid: await self._said(child.id, mid, scrubber) for mid in readers}
        await self.s.commit()  # a local model may need minutes: hold no transaction meanwhile

        found: list[tuple[str, str, uuid.UUID | None]] = []
        if facts.n >= MIN_TRIES:
            need = await self._main_need(facts, data_class, scrubber)
            found += [
                (k, v, None)
                for k, v in (("need", need), ("likes", facts.likes()), ("time", facts.best_time()))
                if v
            ]
        for mid, texts in chats.items():
            found += [(k, v, mid) for k, v in await self._from_chat(texts, data_class, scrubber)]
        return await self._save_notes(review_id, child, found)

    async def _facts(self, child: Child, household: Household, today: date) -> Facts:
        tz = ZoneInfo(household.timezone)
        since = today - MONTH
        acts = self.lib.activities
        tries = [
            (a.domain, tuple(acts[a.activity_id].interests) if a.activity_id in acts else (),
             a.occurred_at.astimezone(tz).hour, a.response)
            for a in await self.s.scalars(select(Attempt).where(Attempt.child_id == child.id, Attempt.date >= since))
        ]  # fmt: skip
        logs = list(
            await self.s.scalars(
                select(DailyLog).where(DailyLog.child_id == child.id, DailyLog.log_date >= since)
            )
        )
        answers = [
            (a.question_code, a.answer.get("v"))
            for a in await self.s.scalars(
                select(ProfileAnswer).where(ProfileAnswer.child_id == child.id, ProfileAnswer.superseded_at.is_(None),
                                            ProfileAnswer.question_code.in_(("L.top_concerns", *HINTS, *AT_LEAST)))
            )
        ]  # fmt: skip
        asked = [x for code, v in answers if code == "L.top_concerns" for x in cast(list[str], v or [])]
        return Facts(
            tries,
            logs,
            list(dict.fromkeys(asked)),
            hints(answers),
        )

    async def _willing(self, household_id: uuid.UUID) -> list[Member]:
        """Guardians who said yes, each for their own chats only."""
        rows = await self.s.scalars(
            select(Member).where(Member.household_id == household_id, Member.status == "active")
        )
        return [
            m for m in rows
            if m.is_guardian and m.user_id
            and "chat_insights" in await self.children.hh.granted_consents(household_id, m.user_id)
        ]  # fmt: skip

    async def _said(self, child_id: uuid.UUID, member_id: uuid.UUID, scrubber: Scrubber) -> list[str]:
        """What this adult wrote in the month, newest first, without names and without any urgent message."""
        rows = await self.s.scalars(
            select(ChatMessage).join(Conversation, Conversation.id == ChatMessage.conversation_id)
            .where(Conversation.child_id == child_id, Conversation.member_id == member_id, ChatMessage.role == "adult",
                   ChatMessage.safety_outcome != "card_llm_off", ChatMessage.created_at > self.clock.now() - MONTH)
            .order_by(ChatMessage.created_at.desc()).limit(200)
        )  # fmt: skip
        out = []
        for m in rows:
            text = self._open(m)["text"]
            if not any(x.protocol in LLM_OFF for x in safety.scan_text(self.settings, text)):
                out.append(scrubber.scrub(text)[:MESSAGE_CHARS])
        return out

    async def _main_need(self, facts: Facts, data_class: DataClass, scrubber: Scrubber) -> str | None:
        choices = facts.needs()
        if len(choices) < 2:
            return choices[0] if choices else None
        try:
            out = await self.gateway.chat_json(
                PURPOSE, prompt("month_need", CHOICES=", ".join(choices)), [{"role": "user", "content": facts.text()}],
                data_class=data_class, scrubber=scrubber, log=self.runs, temperature=0,
            )  # fmt: skip
        except AllProvidersDown:
            return choices[0]
        return next((c for c in choices if c == out.get("need")), choices[0])

    async def _from_chat(
        self, texts: list[str], data_class: DataClass, scrubber: Scrubber
    ) -> list[tuple[str, str]]:
        needs, likes = Counter[str](), Counter[str]()
        system = prompt("month_chat", NEEDS=", ".join(NEEDS), LIKES=", ".join(LIKES))
        for part in batches(texts):
            try:
                out = await self.gateway.chat_json(
                    PURPOSE, system, [{"role": "user", "content": "\n".join(f"{i}. {t}" for i, t in enumerate(part, 1))}],
                    data_class=data_class, scrubber=scrubber, log=self.runs, temperature=0,
                )  # fmt: skip
            except AllProvidersDown:
                break  # without the local model nobody reads the chats
            # Only known codes that point at a real message count; anything else the model writes is dropped.
            if out.get("need") in NEEDS and _proved(out.get("need_from"), len(part)):
                needs[str(out["need"])] += 1
            ideas = out.get("likes")
            for x in ideas if isinstance(ideas, list) else []:
                if isinstance(x, dict) and x.get("code") in LIKES and _proved(x.get("from"), len(part)):
                    likes[str(x["code"])] += 1
        return [("need", k) for k, _ in needs.most_common(1)] + [
            ("likes", k) for k, _ in likes.most_common(2)
        ]

    async def _save_notes(
        self, review_id: uuid.UUID, child: Child, found: list[tuple[str, str, uuid.UUID | None]]
    ) -> int:
        self._log_runs(self.clock.now())
        review = await self.s.get(MonthReview, review_id, populate_existing=True, with_for_update=True)
        if review is None or review.analysed_at is not None:  # deleted or done meanwhile
            await self.s.commit()
            return 0
        review.analysed_at = self.clock.now()
        willing = {m.id for m in await self._willing(child.household_id)}  # a "no" given meanwhile counts
        snap = await self.children.current_snapshot(child.id)
        first = (snap.interest_tags[:1] if snap else []) or [""]
        old = list(await self.s.scalars(select(ChildNote).where(ChildNote.child_id == child.id)))
        known = {(x.kind, x.value, x.owner_id) for x in old}  # also what a parent removed
        known.add(("likes", first[0], None))  # already the first thing every plan looks at
        n = 0
        for kind, value, owner in found:
            if {(kind, value, None), (kind, value, owner)} & known or (owner and owner not in willing):
                continue
            if kind != "likes":  # one main need and one best time from each source: the newest
                for x in old:
                    if (x.kind, x.owner_id, x.status) == (kind, owner, "active"):
                        await self.s.delete(x)
            known.add((kind, value, owner))
            self.s.add(
                ChildNote(child_id=child.id, household_id=child.household_id, kind=kind, value=value, owner_id=owner)
            )  # fmt: skip
            n += 1
        await self.s.commit()
        return n

    # ------------------------------------------------------------------ what parents can see and remove
    async def notes(self, child_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
        ctx, child = await self.children.child_ctx(child_id, user, Action.PLAN_MANAGE)
        rows = await self.s.scalars(
            select(ChildNote)
            .where(ChildNote.child_id == child.id, ChildNote.status == "active",
                   or_(ChildNote.owner_id.is_(None), ChildNote.owner_id == ctx.member.id))
            .order_by(ChildNote.kind.desc(), ChildNote.created_at, ChildNote.id)
        )  # fmt: skip
        return [
            {"id": str(n.id), "kind": n.kind, "value": n.value, "private": n.owner_id is not None}
            for n in rows
        ]

    async def remove_note(self, note_id: uuid.UUID, user: User) -> None:
        n = await self.s.get(ChildNote, note_id, with_for_update=True)
        if n is None or n.status == "removed":
            raise problem(404, "not_found", "Not found")
        ctx, _ = await self.children.child_ctx(n.child_id, user, Action.PLAN_MANAGE)
        if n.owner_id not in (None, ctx.member.id):  # another adult's chat: it does not exist for this one
            raise problem(404, "not_found", "Not found")
        n.status = "removed"
        await self.s.commit()
