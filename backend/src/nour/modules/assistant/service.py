"""One assistant turn (§12.2). Fixed rules come first; a model only words an answer from approved sources."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.ai import language, output_gate
from nour.ai.gateway import AIGateway, AllProvidersDown, DataClass, Run
from nour.ai.retrieval import Chunk, index_for
from nour.config import Settings
from nour.content.library import claim_scanner, intent_router
from nour.core import crypto
from nour.core.clock import Clock
from nour.core.placeholders import Scrubber
from nour.core.policy import Action
from nour.core.ratelimit import RateLimiter
from nour.modules.admin_review.config import current as current_config
from nour.modules.assistant.models import AiRun, ChatMessage, Conversation
from nour.modules.child_profile.models import Child
from nour.modules.household.models import Member
from nour.modules.household.service import Ctx, problem
from nour.modules.identity.models import User
from nour.modules.memory.models import in_use
from nour.modules.planner.input_builder import monday_of
from nour.modules.planner.models import Attempt, PlanSlot, Proposal
from nour.modules.planner.service import MOMENT
from nour.modules.safety import service as safety
from nour.modules.sessions.service import SessionService
from nour.rules_engine.text_safety import LLM_OFF, Match

PROMPTS = Path(__file__).parents[2] / "ai" / "prompts"
KEEP = timedelta(days=90)
PROPOSAL_TTL = timedelta(hours=24)
HISTORY = 6
LOOK_BACK = timedelta(days=14)  # ideas given in this time are not simply given again
ALIKE = 0.5
SAME_ANSWER = 0.8
# "That did not work" or "something else": about the question before, in the three languages.
AGAIN = re.compile(
    r"\b(another|something else|anything else|other (idea|way|option)s?|(did|does|do|is)( not|n'?t) (work|help)\w*|"
    r"not working|tried (that|this|it)|already tried|kuch aur|koi aur|doosr[aiey]\w*|dusr[aiey]\w*|"
    r"(kaam|asar|faida) (nahi|nahin|nai)|nahi (hua|chala))\b|کچھ اور|کوئی اور|دوسر[ایے]|(کام|اثر|فائدہ) نہیں|نہیں (ہوا|چلا)",
    re.I,
)
LANG_NAME = {
    "en": "simple English",
    "ur": "Urdu in Urdu script",
    "ur-Latn": "Roman Urdu (Urdu in Latin letters)",
}
FROM_GUIDE = 0.4  # measured: guides an answer was built on score 0.42 or more, most others clearly less
CITE = re.compile(r"\s*\[S(\d+)\]")


@dataclass
class Repeat:
    """Earlier answers of the last days to the same question, and the guides they used, newest first."""

    topic: str = ""
    answers: list[str] = field(default_factory=list)
    slugs: list[str] = field(default_factory=list)


def answer_of(out: dict[str, Any]) -> str:
    """The reply text. "[S1, S2]" becomes "[S1] [S2]", so every source is checked and no mark is ever shown."""
    text = str(out.get("answer") or "").strip()
    return re.sub(
        r"\[S\d+(?:\s*[,;]\s*S?\d+)+\]", lambda m: " ".join(f"[S{n}]" for n in re.findall(r"\d+", m[0])), text
    )


def prompt(name: str, **parts: str) -> str:
    text = re.sub(r"<!--.*?-->\n", "", (PROMPTS / f"{name}.md").read_text(encoding="utf-8"))
    for key, value in parts.items():
        text = text.replace(f"%{key}%", value)
    return text


@dataclass
class Turn:
    """What one reply consists of. Text keeps placeholders until it is shown."""

    lang: str
    text: str = ""
    intent: str = "guide"
    outcome: str = "template"
    cards: list[dict[str, Any]] = field(default_factory=list)  # {key, topic}
    buttons: list[dict[str, str]] = field(default_factory=list)  # {chip, label} or {link}
    sources: list[dict[str, str]] = field(default_factory=list)
    proposal: str | None = None
    again: bool = False  # the parent asked about this before
    banner: str | None = None
    calls: int = 0
    private: bool = False  # written with the child's notes: never shown to an outside model

    def content(self) -> dict[str, Any]:
        return {
            k: getattr(self, k)
            for k in ("text", "cards", "buttons", "sources", "proposal", "banner", "private")
        }


class AssistantService(SessionService):
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        clock: Clock,
        limiter: RateLimiter,
        gateway: AIGateway,
    ) -> None:
        super().__init__(session, settings, clock, limiter)
        self.gateway = gateway
        self.runs: list[Run] = []

    # ------------------------------------------------------------------ storage
    def _seal(self, mid: uuid.UUID, content: dict[str, Any]) -> bytes:
        raw = json.dumps(content, ensure_ascii=False).encode()
        return crypto.encrypt(crypto.data_key(self.settings), raw, f"chat:{mid}")

    def _open(self, m: ChatMessage) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            crypto.decrypt(crypto.data_key(self.settings), m.enc_content, f"chat:{m.id}")
        )
        return data

    async def start(self, child_id: uuid.UUID, user: User) -> Conversation:
        ctx, child = await self.children.child_ctx(child_id, user, Action.ASSISTANT_USE)
        c = Conversation(
            child_id=child.id, household_id=child.household_id, member_id=ctx.member.id, retain_until=self.clock.now() + KEEP
        )  # fmt: skip
        self.s.add(c)
        await self.s.commit()
        return c

    async def mine(self, child_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
        ctx, child = await self.children.child_ctx(child_id, user, Action.CHILD_READ)
        rows = await self.s.scalars(
            select(Conversation)
            .where(Conversation.child_id == child.id, Conversation.member_id == ctx.member.id)
            .order_by(Conversation.created_at.desc())
            .limit(50)
        )
        return [{"id": str(c.id), "created_at": c.created_at.isoformat()} for c in rows]

    async def own(self, conv_id: uuid.UUID, user: User, action: Action) -> tuple[Ctx, Child, Conversation]:
        """Anybody who is not the author gets the same 404 as for a conversation that does not exist."""
        c = await self.s.scalar(
            select(Conversation)
            .join(Member, Member.id == Conversation.member_id)
            .where(Conversation.id == conv_id, Member.user_id == user.id)
        )
        if c is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.children.child_ctx(c.child_id, user, action)
        return ctx, child, c

    async def history(self, conv_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
        ctx, child, c = await self.own(conv_id, user, Action.CHILD_READ)
        scrubber = await self._scrubber(child)
        rows = await self.s.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == c.id).order_by(ChatMessage.created_at, ChatMessage.id)
        )  # fmt: skip
        return [await self._out(m, child, ctx, scrubber) for m in rows]

    async def remove(self, conv_id: uuid.UUID, user: User) -> None:
        _, _, c = await self.own(conv_id, user, Action.CHILD_READ)
        await self.s.delete(c)
        await self.s.commit()

    async def rate(self, message_id: uuid.UUID, user: User, rating: str) -> None:
        m = await self.s.get(ChatMessage, message_id)
        if m is None or m.role != "assistant":
            raise problem(404, "not_found", "Not found")
        await self.own(m.conversation_id, user, Action.CHILD_READ)
        m.rating = rating
        await self.s.commit()

    async def _out(self, m: ChatMessage, child: Child, ctx: Ctx, scrubber: Scrubber) -> dict[str, Any]:
        data = self._open(m)
        proposal = None
        if data.get("proposal"):
            p = await self.s.get(Proposal, uuid.UUID(data["proposal"]))
            if p is not None:
                live = p.status == "proposed" and p.expires_at > self.clock.now()
                proposal = self.proposal_out(p, m.language) | {"status": p.status if not live else "open"}
        today = self.today(ctx.household)
        cards = [
            safety.card(self.lib, c["key"], m.language, child.nickname, today, topic=c.get("topic"))
            for c in data.get("cards", [])
        ]
        return {
            "id": str(m.id), "role": m.role, "text": scrubber.restore(data["text"]) if m.role == "assistant" else data["text"],
            "language": m.language, "created_at": m.created_at.isoformat(), "cards": cards, "proposal": proposal,
            "buttons": data.get("buttons", []), "sources": data.get("sources", []), "banner": data.get("banner"),
            "rating": m.rating, "intent": m.intent, "outcome": m.safety_outcome,
        }  # fmt: skip

    async def _scrubber(self, child: Child) -> Scrubber:
        """Every name in the household in one fixed order, so stored placeholders keep their meaning."""
        members = list(
            await self.s.scalars(
                select(Member)
                .where(Member.household_id == child.household_id)
                .order_by(Member.created_at, Member.id)
            )
        )
        users = {
            u.id: u for u in await self.s.scalars(select(User).where(User.id.in_([m.user_id for m in members if m.user_id])))
        }  # fmt: skip
        names, guardians, others = {"{CHILD}": child.nickname}, iter("AB"), 0
        for m in members:
            user = users.get(m.user_id) if m.user_id else None
            letter = next(guardians, None) if m.is_guardian else None
            others += letter is None
            names[f"{{GUARDIAN_{letter}}}" if letter else f"{{MEMBER_{others}}}"] = " ".join(
                {m.display_name, user.display_name if user else ""}
            ).strip()
        return Scrubber(names)

    # ------------------------------------------------------------------ the turn
    async def send(
        self, conv_id: uuid.UUID, user: User, text: str, client_id: uuid.UUID, chip: str | None
    ) -> dict[str, Any]:
        ctx, child, conv = await self.own(conv_id, user, Action.ASSISTANT_USE)
        # One turn at a time per conversation; a repeated send returns the first answer.
        await self.s.scalar(select(Conversation.id).where(Conversation.id == conv.id).with_for_update())
        scrubber = await self._scrubber(child)
        seen = await self.s.scalar(
            select(ChatMessage).where(
                ChatMessage.conversation_id == conv.id, ChatMessage.client_message_id == client_id
            )
        )
        if seen is not None:
            reply = await self.s.scalar(select(ChatMessage).where(ChatMessage.reply_to == seen.id))
            if reply is None:
                raise problem(409, "still_working", "The first message is still being answered")
            return await self._out(reply, child, ctx, scrubber)

        now = self.clock.now()
        lang = language.detect(text, user.preferred_locale)
        turn = await self._answer(ctx, child, conv, text, lang, chip, scrubber)
        mine = ChatMessage(
            id=uuid.uuid4(), conversation_id=conv.id, role="adult", client_message_id=client_id, language=lang,
            safety_outcome=turn.outcome, created_at=now,
        )  # fmt: skip
        mine.enc_content = self._seal(mine.id, {"text": text})
        self.s.add(mine)
        await self.s.flush()
        reply = ChatMessage(
            id=uuid.uuid4(), conversation_id=conv.id, role="assistant", reply_to=mine.id, language=lang, intent=turn.intent,
            safety_outcome=turn.outcome, llm_calls=turn.calls, created_at=now + timedelta(milliseconds=1),
        )  # fmt: skip
        reply.enc_content = self._seal(reply.id, turn.content())
        self.s.add(reply)
        self._log_runs(now)
        await self.s.commit()
        return await self._out(reply, child, ctx, scrubber)

    def _log_runs(self, now: datetime) -> None:
        self.s.add_all(AiRun(**vars(r), created_at=now) for r in self.runs)
        self.runs = []

    async def _answer(
        self,
        ctx: Ctx,
        child: Child,
        conv: Conversation,
        text: str,
        lang: str,
        chip: str | None,
        scrubber: Scrubber,
    ) -> Turn:
        turn = Turn(lang)
        matches = safety.scan_text(self.settings, text)
        repeat = await self._repeat(ctx, child, text, lang)
        for m in matches:
            if m.protocol != "forbidden":
                await safety.record_text_match(self.s, ctx.member, m, "chat")
        urgent = [m for m in matches if m.protocol in LLM_OFF]
        if urgent:  # D-27: approved card only, no model
            return self._urgent(turn, conv, urgent)
        if conv.post_crisis:
            conv.post_crisis = False
            turn.text, turn.intent = self.lib.assistant["after_crisis"][lang], "after_crisis"
            turn.buttons = [{"link": "support"}]
            return turn
        signs = [m for m in matches if m.protocol == "development"]
        if signs:
            turn.cards = [{"key": "three_questions", "topic": signs[0].key}]
            turn.buttons = [{"link": f"checkin:{signs[0].key}"}]
            turn.intent = "sign"
        refused = [m for m in matches if m.protocol == "forbidden"]
        if refused:
            turn.text, turn.intent, turn.outcome = (
                self.lib.refusals[refused[0].key][lang],
                refused[0].key,
                "template_refusal",
            )
            return turn
        intent = chip or next((m.key for m in intent_router(self.settings.content_path).scan(text)), None)
        # The fixed tips are general. "Something else" and a situation with its own guide deserve a fitting answer.
        fitting = any(c.needs for c in index_for(self.lib, lang).search(text))
        if not chip and intent and intent.startswith("stuck") and (repeat.answers or fitting):
            intent = None
        if intent and (not signs or intent == "off_topic") and await self._routed(turn, ctx, child, intent):
            return turn
        return await self._generate(turn, ctx, child, conv, scrubber.scrub(text), scrubber, repeat)

    async def _repeat(self, ctx: Ctx, child: Child, text: str, lang: str) -> Repeat:
        """What this adult was already told about the same question, newest first. Only their own chats (D-06)."""
        rows = list(await self.s.scalars(
            select(ChatMessage).join(Conversation, Conversation.id == ChatMessage.conversation_id)
            .where(Conversation.member_id == ctx.member.id, Conversation.child_id == child.id,
                   ChatMessage.safety_outcome != "card_llm_off", ChatMessage.created_at > self.clock.now() - LOOK_BACK)
            .order_by(ChatMessage.created_at.desc()).limit(40)
        ))  # fmt: skip
        index, out = index_for(self.lib, lang), Repeat()
        asked, before = {}, ""  # "something else" stands for the question before it
        for m in reversed(rows):
            if m.role == "adult":
                said = self._open(m)["text"]
                before = asked[m.id] = before if before and AGAIN.search(said) else said
        if before and AGAIN.search(text):
            out.topic = before
        for m in rows:
            question = asked.get(m.reply_to) if m.reply_to else None
            data = self._open(m)
            if question and data["text"] and index.alike(question, out.topic or text) >= ALIKE:
                out.answers.append("" if data.get("private") else data["text"])
                out.slugs += [x["slug"] for x in data.get("sources", [])]
        return out

    def _urgent(self, turn: Turn, conv: Conversation, urgent: list[Match]) -> Turn:
        order = {"emergency": 0, "crisis": 1, "safeguarding": 2}
        first = min(urgent, key=lambda m: order[m.protocol])
        turn.cards = [{"key": k} for k in dict.fromkeys(m.key for m in (first, *urgent))]
        turn.intent, turn.outcome = first.protocol, "card_llm_off"
        turn.buttons = [{"link": "support"}]
        conv.post_crisis = any(m.protocol == "crisis" for m in urgent)
        return turn

    async def _routed(self, turn: Turn, ctx: Ctx, child: Child, intent: str) -> bool:
        """Questions the app can answer itself, in approved words."""
        say = self.lib.assistant
        kind, _, branch = intent.partition(":")
        turn.intent = kind
        if kind in self.lib.refusals:
            turn.text, turn.outcome = self.lib.refusals[kind][turn.lang], "template_refusal"
        elif kind == "stuck":
            tips = next((b.get(turn.lang)[1:] for b in self.lib.tree if b.code == branch), None)
            if tips:
                turn.text = " ".join(tips)
                turn.buttons = [{"chip": "easier"}, {"link": "plan"}]
            else:
                turn.text = say["stuck"][turn.lang]
                turn.buttons = [
                    {"chip": f"stuck:{b.code}", "label": b.get(turn.lang)[0]} for b in self.lib.tree
                ]
        elif kind == "distress":
            turn.text = say["distress"][turn.lang]
            earlier = await self.s.scalar(
                select(func.count()).select_from(ChatMessage).join(Conversation, Conversation.id == ChatMessage.conversation_id)
                .where(Conversation.member_id == ctx.member.id, ChatMessage.intent == "distress",
                       ChatMessage.created_at > self.clock.now() - timedelta(days=14))
            )  # fmt: skip
            turn.buttons = [{"chip": "easier"}, {"link": "support"}]
            if (earlier or 0) >= 2:
                turn.text += " " + say["soft_support"][turn.lang]
                turn.cards = [{"key": "crisis_soft"}]
        elif kind == "easier":
            await self._easier(turn, ctx, child)
        elif kind == "today":
            slots = await self._open_slots(ctx, child)
            names = [f"{s.start} {self.lib.activities[s.activity_id].get(turn.lang)[0]}" for s in slots]
            turn.text = "\n".join(names) or say["nothing_today"][turn.lang]
            turn.buttons = [{"link": "today"}, {"chip": "easier"}] if names else []
        elif kind in say:
            turn.text = say[kind][turn.lang]
        else:
            return False
        return True

    async def _open_slots(self, ctx: Ctx, child: Child) -> list[PlanSlot]:
        """This adult's own activities of today that are still to do."""
        today = self.today(ctx.household)
        plan = await self.live_plan(child.id, monday_of(today))
        if plan is None or plan.paused_at is not None:
            return []
        return [
            s for s in await self.slots(plan.id)
            if s.date == today and s.status == "planned" and s.slot_kind != MOMENT and ctx.member.id in s.member_ids
            and s.activity_id in self.lib.activities
        ]  # fmt: skip

    async def _easier(self, turn: Turn, ctx: Ctx, child: Child) -> None:
        slots = await self._open_slots(ctx, child)
        if not slots:
            turn.text = self.lib.assistant["nothing_today"][turn.lang]
            return
        turn.text = self.lib.assistant["easier"][turn.lang]
        for s in slots:
            easier = self.lib.step(s.activity_id, -1)
            if easier and await self._propose_swap(turn, ctx, child, s, easier):
                return
        turn.proposal = await self._offer(ctx, child, "LIGHT-MODE", {})
        if turn.proposal is None:
            turn.text = self.lib.assistant["distress"][turn.lang]

    async def _propose_swap(self, turn: Turn, ctx: Ctx, child: Child, slot: PlanSlot, slug: str) -> bool:
        act = self.lib.activities.get(slug)
        months = self.children.child_out_age(child, self.today(ctx.household))
        if act is None or slug in await self.disabled() or not act.age[0] <= months <= act.age[1]:
            return False
        turn.proposal = await self._offer(
            ctx, child, "SWAP-SLOT", {"slot_id": str(slot.id), "activity_id": slug, "from": slot.activity_id}
        )
        return turn.proposal is not None

    async def _offer(self, ctx: Ctx, child: Child, code: str, payload: dict[str, Any]) -> str | None:
        """A proposal changes nothing until this guardian taps yes within 24 hours (D-19)."""
        if not ctx.member.is_guardian:
            return None
        p = Proposal(
            id=uuid.uuid4(), child_id=child.id, household_id=child.household_id, rule_code=code, payload=payload,
            member_id=ctx.member.id, expires_at=self.clock.now() + PROPOSAL_TTL,
        )  # fmt: skip
        self.s.add(p)
        return str(p.id)

    # ------------------------------------------------------------------ model part
    async def _quota_left(self, ctx: Ctx, limits: dict[str, bool | int]) -> bool:
        now = self.clock.now().astimezone(ZoneInfo(ctx.household.timezone))
        base = (
            select(func.count()).select_from(ChatMessage).join(Conversation, Conversation.id == ChatMessage.conversation_id)
            .where(ChatMessage.llm_calls > 0, ChatMessage.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0))
        )  # fmt: skip
        own = await self.s.scalar(base.where(Conversation.member_id == ctx.member.id)) or 0
        home = await self.s.scalar(base.where(Conversation.household_id == ctx.household.id)) or 0
        return own < int(limits["assistant.per_adult_day"]) and home < int(
            limits["assistant.per_household_day"]
        )

    async def _generate(
        self, turn: Turn, ctx: Ctx, child: Child, conv: Conversation, question: str, scrubber: Scrubber,
        repeat: Repeat,
    ) -> Turn:  # fmt: skip
        today = self.today(ctx.household)
        months = self.children.child_out_age(child, today)
        hidden = await self.disabled()
        index = index_for(self.lib, turn.lang)
        found = index.search(
            scrubber.scrub(repeat.topic) or question, months, hidden, 8 if repeat.answers else 4
        )
        if repeat.answers:  # ideas not given yet come first, then the one given longest ago
            last = {slug: i for i, slug in reversed(list(enumerate(repeat.slugs)))}
            found = sorted(found, key=lambda c: (c.slug in last, -last.get(c.slug, 0)))[:4]
            turn.again = True
        if not found:  # no approved guidance means no generated answer
            turn.text, turn.outcome = self.lib.refusals["no_source"][turn.lang], "template"
            turn.intent = turn.intent if turn.cards else "no_source"
            return turn
        config = await current_config(self.s)
        if config["assistant.enabled"] is not True:
            return self._guide(turn, found, "resting")
        if not await self._quota_left(ctx, config):
            return self._guide(turn, found, "quota")
        slots = await self._open_slots(ctx, child)
        context = await self._context(ctx, child, months, slots, turn.lang)
        sources = "\n".join(f"[S{i}] {self._chunk(c)}" for i, c in enumerate(found, 1))
        refer = bool(turn.cards) or (ctx.member.is_guardian and await self.open_referral(child.id))
        notice = "CARD: an approved safety or referral card is already on the screen." if refer else ""
        told = [scrubber.scrub(x)[:300] for x in repeat.answers if x][:3]
        if repeat.answers:
            notice += (
                "\nREPEAT: the parent asks about this again. Give one clearly different idea from SOURCES, never one from "
                "ALREADY TOLD. Begin with the new idea itself, or with one short line about what the parent just wrote. Use a "
                "different opening, shape and closing question than in ALREADY TOLD. Do not announce that the earlier idea "
                "failed unless the parent said so.\nALREADY TOLD:\n- " + "\n- ".join(told)
            )
        system = prompt(
            "assistant", LANG=LANG_NAME[turn.lang], NOTICE=notice, CONTEXT=context, SOURCES=sources
        )
        memory = self._memory(await in_use(self.s, child.id, ctx.member.id))
        messages = [
            *await self._recent(conv, scrubber),
            {"role": "user", "content": f"<user_note>{question}</user_note>"},
        ]
        data_class: DataClass = "pilot_real" if ctx.household.data_mode == "pilot_real" else "fictional"
        try:
            turn.calls = 1
            out = await self.gateway.chat_json(
                "chat",
                system,
                messages,
                data_class=data_class,
                scrubber=scrubber,
                log=self.runs,
                private=memory,
            )
            extra = await self._tool(out.get("tool_request"), child, found, turn.lang, months, hidden)
            if extra:
                turn.calls = 2
                sources = "\n".join(f"[S{i}] {self._chunk(c)}" for i, c in enumerate(found, 1))
                system = prompt("assistant", LANG=LANG_NAME[turn.lang], NOTICE=notice, CONTEXT=f"{context}\nTOOL DATA: {extra}",
                                SOURCES=sources)  # fmt: skip
                out = await self.gateway.chat_json(
                    "chat",
                    system,
                    messages,
                    data_class=data_class,
                    scrubber=scrubber,
                    log=self.runs,
                    private=memory,
                )

            def refused(text: str) -> bool:
                if any(index.alike(text, old) >= SAME_ANSWER for old in told):
                    return True  # the same advice once more is no help
                return bool(output_gate.check(
                    text, lang=turn.lang, sources=len(found), scanner=claim_scanner(self.settings.content_path),
                    placeholders=scrubber.names, open_card=refer,
                ))  # fmt: skip

            answer, author = scrubber.scrub(answer_of(out)), self.runs[-1].provider
            if refused(answer) and turn.calls == 1 and self.gateway.has_other("chat", author):
                # Another model tries once. With the judge this is still at most three calls (D-31).
                turn.calls = 2
                out = await self.gateway.chat_json(
                    "chat",
                    system,
                    messages,
                    data_class=data_class,
                    scrubber=scrubber,
                    log=self.runs,
                    avoid=author,
                    private=memory,
                )
                answer, author = scrubber.scrub(answer_of(out)), self.runs[-1].provider
            if refused(answer):
                return self._guide(turn, found, None)
            turn.calls += 1
            turn.private = bool(memory) and self.gateway.is_local(author)
            verdict = await self.gateway.chat_json(
                "judge", prompt("judge", CONTEXT=f"{context}\n{memory}" if turn.private else context, SOURCES=sources),
                [{"role": "user", "content": f"MESSAGE: {question}\nANSWER: {answer}"}],
                data_class=data_class, scrubber=scrubber, log=self.runs, temperature=0, avoid=author,
                local_only=turn.private,
            )  # fmt: skip
        except AllProvidersDown:
            return self._guide(turn, found, "resting")
        if verdict.get("flag") in (
            "crisis",
            "safeguarding",
        ):  # only ever adds help; the rules decide everything else
            turn.cards.append({"key": "crisis_soft"})
            return self._guide(turn, found, None)
        if verdict.get("safe") is not True or verdict.get("grounded") is not True:
            return self._guide(turn, found, None)
        cited = sorted({int(n) for n in CITE.findall(answer)})
        turn.text, turn.outcome = CITE.sub("", answer).strip(), "passed"
        used = [found[n - 1] for n in cited]
        if (
            not used and found
        ):  # some models forget the mark: name the guide only if the answer clearly follows it
            best = max(found, key=lambda c: index.alike(turn.text, c.text))
            used = [best] if index.alike(turn.text, best.text) >= FROM_GUIDE else []
        turn.sources = [self._source(c) for c in used]
        await self._model_proposal(turn, ctx, child, slots, found, out.get("proposal"))
        return turn

    @staticmethod
    def _chunk(c: Chunk) -> str:
        return c.text if c.kind == "guide" else f"({c.kind} {c.slug}) {c.title}: {c.text}"

    @staticmethod
    def _source(c: Chunk) -> dict[str, str]:
        return {"slug": c.slug, "kind": c.kind, "title": c.title}

    def _guide(self, turn: Turn, found: list[Chunk], banner: str | None) -> Turn:
        """Approved text, word for word, when no checked answer is available (§12.12)."""
        best = next((c for c in found if c.kind == "guide"), found[0])
        lead = self.lib.assistant["another" if turn.again else "fallback"][turn.lang]
        turn.text = best.text if banner else f"{lead} {best.text}"
        turn.outcome, turn.banner, turn.sources = "template_fallback", banner, [self._source(best)]
        return turn

    async def _recent(self, conv: Conversation, scrubber: Scrubber) -> list[dict[str, str]]:
        """The last few turns without any crisis turn. Names are replaced again, every time."""
        rows = await self.s.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == conv.id, ChatMessage.safety_outcome != "card_llm_off")
            .order_by(ChatMessage.created_at.desc()).limit(HISTORY)
        )  # fmt: skip
        out = []
        for m in reversed(list(rows)):
            data = self._open(m)
            text = scrubber.scrub(data["text"])[:600]
            if text and not data.get("private"):
                out.append({"role": "user" if m.role == "adult" else "assistant", "content": text})
        return out

    @staticmethod
    def _memory(notes: dict[str, list[str]]) -> str:
        """What Noor learned, in plain words, for a model on our own computer only."""
        names = {"need": "needs most help with", "likes": "likes most", "time": "best time of day"}
        return "\n".join(f"{names[k]}: {', '.join(v)}" for k, v in notes.items() if v)

    async def _context(self, ctx: Ctx, child: Child, months: int, slots: list[PlanSlot], lang: str) -> str:
        """Only what an answer needs. Structured facts: no names, no free text, no routine details (§12.4)."""
        snap = await self.children.current_snapshot(child.id)
        lines = [
            f"child: {{CHILD}}, {months} months",
            f"adult role: {'guardian' if ctx.member.is_guardian else 'caregiver'}",
        ]
        if snap is not None:
            lines += [
                f"talks at level {snap.communication_level or 'unknown'} of 5",
                f"likes: {', '.join(snap.interest_tags) or 'unknown'}",
                f"calms with: {', '.join(snap.calming_strategies) or 'unknown'}",
            ]
        for i, s in enumerate(slots, 1):
            title = self.lib.activities[s.activity_id].get(lang)[0]
            lines.append(f"slot {i} today: {s.start}, {s.minutes} min, {title} (id {s.activity_id}; can change to {', '.join(s.alternatives) or '-'})")  # fmt: skip
        return "\n".join(lines if slots else [*lines, "nothing is left to do today"])

    async def _tool(
        self, request: Any, child: Child, found: list[Chunk], lang: str, months: int, hidden: frozenset[str]
    ) -> str | None:
        """Read-only tools; at most one per turn (D-31). New approved texts become extra sources."""
        if not isinstance(request, dict) or not isinstance(request.get("args", {}), dict):
            return None
        name, args = request.get("name"), request.get("args", {})
        if name == "get_recent_progress":
            since = self.clock.now().date() - timedelta(days=14)
            rows = list(
                await self.s.scalars(
                    select(Attempt).where(Attempt.child_id == child.id, Attempt.date >= since)
                )
            )
            good = sum(a.response == "engaged" for a in rows)
            return f"last 14 days: {len(rows)} activities done, {good} went well"
        new: list[Chunk] = []
        index = index_for(self.lib, lang)
        if name == "search_knowledge":
            new = index.search(str(args.get("query", ""))[:200], months, hidden, 2)
        elif name == "get_activity":
            new = [c for c in index.chunks if c.slug == args.get("activity_id") and c.slug not in hidden]
        new = [c for c in new if c not in found]
        found.extend(new)
        return "new sources were added below" if new else None

    async def _model_proposal(
        self, turn: Turn, ctx: Ctx, child: Child, slots: list[PlanSlot], found: list[Chunk], idea: Any
    ) -> None:
        """A model may only point at an open slot and at an approved activity it was shown."""
        if not isinstance(idea, dict):
            return
        n, slug = idea.get("slot"), idea.get("activity_id")
        if idea.get("type") == "light_mode":
            turn.proposal = await self._offer(ctx, child, "LIGHT-MODE", {})
        elif idea.get("type") == "swap_activity" and type(n) is int and 1 <= n <= len(slots):
            shown = {c.slug for c in found if c.kind == "activity"} | set(slots[n - 1].alternatives)
            if isinstance(slug, str) and slug in shown and slug != slots[n - 1].activity_id:
                await self._propose_swap(turn, ctx, child, slots[n - 1], slug)

    # ------------------------------------------------------------------ voice
    async def transcribe(self, child_id: uuid.UUID, user: User, audio: bytes, mime: str) -> dict[str, str]:
        ctx, _ = await self.children.child_ctx(child_id, user, Action.ASSISTANT_USE)
        if "voice_input" not in ctx.view.consents:
            raise problem(403, "consent_required", "Voice typing needs your consent")
        data_class: DataClass = "pilot_real" if ctx.household.data_mode == "pilot_real" else "fictional"
        try:
            text = await self.gateway.transcribe(audio, mime, data_class=data_class, log=self.runs)
        except AllProvidersDown as e:
            raise problem(503, "voice_unavailable", "Voice typing is not available now") from e
        finally:
            self._log_runs(self.clock.now())
            await self.s.commit()
        if not text:
            raise problem(422, "nothing_heard", "No speech was heard")
        return {"text": text[:1000], "language": language.detect(text, user.preferred_locale)}


async def purge_old(session: AsyncSession, now: datetime) -> int:
    """Daily: conversations after 90 days, call metadata after 90 days."""
    n = len(
        list(
            await session.scalars(
                delete(Conversation).where(Conversation.retain_until < now).returning(Conversation.id)
            )
        )
    )
    await session.execute(delete(AiRun).where(AiRun.created_at < now - KEEP))
    await session.commit()
    return n


async def purge_private_chats(session: AsyncSession, household_id: uuid.UUID, user_id: uuid.UUID) -> None:
    mine = select(Member.id).where(Member.household_id == household_id, Member.user_id == user_id)
    await session.execute(delete(Conversation).where(Conversation.member_id.in_(mine)))
