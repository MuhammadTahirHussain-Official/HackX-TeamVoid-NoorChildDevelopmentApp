"""Child profile service (M3, §4.4, §5.3, §17.2).

Guardians write; caregivers read (with C7) and suggest edits that a guardian approves (FR-CHD-13). Each guardian's
answers are stored separately; the snapshot follows IL-21. Changes to fact fields re-run the referral rules
(FR-CHD-08) and changes that affect planning ask for a re-plan of the remaining days.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.config import Settings
from nour.core import audit, crypto
from nour.core.clock import Clock
from nour.core.policy import Action
from nour.core.ratelimit import RateLimiter
from nour.modules.child_profile import age as agemod
from nour.modules.child_profile import questionnaire as qn
from nour.modules.child_profile.models import (
    Child,
    EditSuggestion,
    ProfileAnswer,
    ProfileSnapshot,
    ScreenTrigger,
    TimelineBlock,
    TimePreference,
)
from nour.modules.child_profile.schemas import (
    ChildIn,
    ChildOut,
    ChildPatch,
    DecisionIn,
    HistoryItem,
    IntakeStatusOut,
    MissingField,
    ProfileOut,
    ScreenTriggerOut,
    ScreenTriggersIn,
    SectionProgress,
    SuggestionIn,
    SuggestionOut,
    TimelineIn,
    TimelineOut,
    TimePrefOut,
    TimePrefsIn,
)
from nour.modules.child_profile.snapshot import Answer, SnapshotData, compute
from nour.modules.household.models import Household, Member
from nour.modules.household.service import Ctx, HouseholdService, problem
from nour.modules.identity.models import User
from nour.modules.notifications.service import notify
from nour.modules.planner import triggers
from nour.modules.routines.blocks import BlockError, RawBlock, normalise
from nour.modules.routines.grid import fmt, parse_hhmm
from nour.modules.safety import service as safety

LIVE_CHILD = ("active",)
DERIVED_OFFSET_MIN = 30  # [CFG: CA] worst window before meals (hunger) and before nap/bed (tiredness)


def hhmm(t: time | None) -> str | None:
    return t.strftime("%H:%M") if t else None


class ChildService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock, limiter: RateLimiter) -> None:
        self.s = session
        self.settings = settings
        self.clock = clock
        self.hh = HouseholdService(session, settings, clock, limiter)
        self.q = qn.load(settings.content_path)

    # ---------------------------------------------------------------- helpers
    def now(self) -> datetime:
        return self.clock.now()

    def today(self, household: Household) -> date:
        return self.now().astimezone(ZoneInfo(household.timezone)).date()

    def _key(self) -> bytes:
        return crypto.data_key(self.settings)

    def _enc(self, text: str, aad: str) -> bytes:
        return crypto.encrypt(self._key(), text.encode(), aad)

    def _dec(self, blob: bytes | None, aad: str) -> str | None:
        return crypto.decrypt(self._key(), blob, aad).decode() if blob else None

    async def child_ctx(self, child_id: uuid.UUID, user: User, action: Action) -> tuple[Ctx, Child]:
        household_id = await self.s.scalar(select(Child.household_id).where(Child.id == child_id))
        if household_id is None:
            raise problem(404, "not_found", "Not found")
        # context() first runs due work (age-out, deletions) and commits it, so the child is loaded afterwards:
        # a deletion that falls due on this very request must already hide the child.
        ctx = await self.hh.context(household_id, user, action)
        child = await self.s.scalar(select(Child).where(Child.id == child_id, Child.status != "deleted"))
        if child is None:
            raise problem(404, "not_found", "Not found")
        return ctx, child

    @staticmethod
    def child_out_age(child: Child, today: date) -> int:
        return agemod.age_months(child.birth_year, child.birth_month, today)

    def child_out(self, ctx: Ctx, child: Child) -> ChildOut:
        months = agemod.age_months(child.birth_year, child.birth_month, self.today(ctx.household))
        out = ChildOut(
            id=child.id,
            household_id=child.household_id,
            nickname=child.nickname,
            birth_year=child.birth_year,
            birth_month=child.birth_month,
            age_months=months,
            age_band=agemod.age_band(max(months, agemod.MIN_MONTHS_FLAGGED)),
            sex=child.sex,
            avatar_code=child.avatar_code,
            status=child.status,
            under_24_starter=months < agemod.MIN_MONTHS,
            intake_submitted=child.intake_submitted_at is not None,
            age_out_on=agemod.turns_72_on(child.birth_year, child.birth_month).isoformat(),
            row_version=child.row_version,
        )
        if ctx.member.is_guardian:
            out.home_languages = list(child.home_languages)
            out.born_early = child.born_early
            out.diagnosis_status = child.diagnosis_status
            out.diagnosis_detail = self._dec(child.enc_diagnosis_detail, f"child:{child.id}:diagnosis")
            out.in_therapy = child.in_therapy
            out.therapy_types = list(child.therapy_types)
        return out

    def _age_check(self, household: Household, year: int, month: int) -> agemod.AgeCheck:
        try:
            return agemod.check_registration(
                year, month, self.today(household), allow_under_24=self.settings.allow_under_24m
            )
        except agemod.AgeError as exc:
            raise problem(422, f"age_{exc.code}", "Age outside the programme range") from exc

    # ---------------------------------------------------------------- children
    async def list_children(self, household_id: uuid.UUID, user: User) -> list[ChildOut]:
        ctx = await self.hh.context(household_id, user, Action.CHILD_READ)
        rows = await self.s.scalars(
            select(Child)
            .where(Child.household_id == household_id, Child.status != "deleted")
            .order_by(Child.id)
        )
        return [self.child_out(ctx, c) for c in rows]

    async def create_child(self, household_id: uuid.UUID, user: User, body: ChildIn) -> ChildOut:
        ctx = await self.hh.context(household_id, user, Action.CHILD_WRITE)
        existing = await self.s.scalar(
            select(func.count()).where(Child.household_id == household_id, Child.status == "active")
        )
        if existing:
            raise problem(409, "child_exists", "This family already has a child profile")
        check = self._age_check(ctx.household, body.birth_year, body.birth_month)
        child = Child(
            household_id=household_id,
            nickname=body.nickname.strip(),
            birth_year=body.birth_year,
            birth_month=body.birth_month,
            sex=body.sex,
            avatar_code=body.avatar_code,
            home_languages=body.home_languages,
            born_early=body.born_early,
            diagnosis_status=body.diagnosis_status,
            in_therapy=body.in_therapy,
            therapy_types=body.therapy_types,
            under_24_starter=check.under_24_starter,
            is_fictional=ctx.household.data_mode == "fictional",
            created_by=user.id,
        )
        self.s.add(child)
        await self.s.flush()
        if body.diagnosis_detail:
            child.enc_diagnosis_detail = self._enc(body.diagnosis_detail, f"child:{child.id}:diagnosis")
        audit.record(
            self.s,
            user.id,
            "child.create",
            ("child", child.id),
            {"age_band": check.band},
            household_id=household_id,
            child_id=child.id,
        )
        await self.s.commit()
        return self.child_out(ctx, child)

    async def get_child(self, child_id: uuid.UUID, user: User) -> ChildOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        return self.child_out(ctx, child)

    async def patch_child(
        self, child_id: uuid.UUID, user: User, body: ChildPatch, if_match: int | None
    ) -> ChildOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        self._match(child, if_match)
        changes = body.model_dump(exclude_unset=True)
        if "birth_year" in changes or "birth_month" in changes:
            year = changes.get("birth_year") or child.birth_year
            month = changes.get("birth_month") or child.birth_month
            check = self._age_check(ctx.household, year, month)
            child.under_24_starter = check.under_24_starter
        detail = changes.pop("diagnosis_detail", None) if "diagnosis_detail" in changes else ...
        for key, value in changes.items():
            if value is not None:
                setattr(child, key, value.strip() if key == "nickname" else value)
        if detail is not ...:
            child.enc_diagnosis_detail = (
                self._enc(detail, f"child:{child.id}:diagnosis")
                if isinstance(detail, str) and detail
                else None
            )
        child.row_version += 1
        audit.record(
            self.s,
            user.id,
            "child.update",
            ("child", child.id),
            {"fields": sorted(k for k in body.model_dump(exclude_unset=True) if k != "diagnosis_detail")},
            household_id=child.household_id,
            child_id=child.id,
        )
        if {"in_therapy", "birth_year", "birth_month"} & changes.keys():
            await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        await self.s.commit()
        return self.child_out(ctx, child)

    @staticmethod
    def _match(child: Child, if_match: int | None) -> None:
        if if_match is not None and if_match != child.row_version:
            raise problem(412, "version_conflict", "Someone else changed this; reload and try again")

    # ---------------------------------------------------------------- answers
    async def _current_answers(self, child_id: uuid.UUID) -> list[ProfileAnswer]:
        rows = await self.s.scalars(
            select(ProfileAnswer).where(
                ProfileAnswer.child_id == child_id, ProfileAnswer.superseded_at.is_(None)
            )
        )
        return list(rows)

    def _value(self, row: ProfileAnswer) -> Any:
        if row.enc_text is not None:
            return self._dec(row.enc_text, f"answer:{row.child_id}:{row.question_code}")
        return row.answer.get("v")

    async def get_answers(self, child_id: uuid.UUID, section: str, user: User) -> dict[str, Any]:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        self._section(section)
        rows = await self._current_answers(child.id)
        return {
            r.question_code: self._value(r)
            for r in rows
            if r.member_id == ctx.member.id and r.question_code.startswith(f"{section}.")
        }

    def _section(self, section: str) -> None:
        if section not in self.q.sections:
            raise problem(404, "not_found", "Not found")

    async def put_answers(
        self, child_id: uuid.UUID, section: str, user: User, answers: dict[str, Any]
    ) -> tuple[dict[str, Any], list[str]]:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        self._section(section)
        clean: dict[str, Any] = {}
        for code, value in answers.items():
            question = self.q.questions.get(code)
            if question is None or question.section != section:
                raise problem(422, "unknown_question", "Unknown question")
            try:
                clean[code] = qn.validate_answer(question, value)
            except qn.AnswerError as exc:
                err = problem(422, f"answer_{exc.code}", "Answer not accepted")
                err.extra["question"] = code
                raise err from exc
        updated = await self._write_answers(ctx, child, clean)
        if updated:
            audit.record(
                self.s,
                user.id,
                "child.answers",
                ("child", child.id),
                {"section": section, "questions": updated},
                household_id=child.household_id,
                child_id=child.id,
            )
            await self._after_change(ctx, child, updated)
            await self.s.commit()
        mine = await self.get_answers(child_id, section, user)
        return mine, updated

    async def _write_answers(self, ctx: Ctx, child: Child, clean: dict[str, Any]) -> list[str]:
        now = self.now()
        current = {
            r.question_code: r for r in await self._current_answers(child.id) if r.member_id == ctx.member.id
        }
        updated: list[str] = []
        for code, value in clean.items():
            old = current.get(code)
            if old is not None and self._value(old) == value:
                continue
            if old is not None:
                old.superseded_at = now
                await self.s.flush()
            row = ProfileAnswer(
                child_id=child.id,
                household_id=child.household_id,
                question_code=code,
                member_id=ctx.member.id,
                answer={"v": value} if not self.q.questions[code].is_text else {"v": None},
                answered_at=now,
            )
            if self.q.questions[code].is_text:
                row.enc_text = self._enc(str(value), f"answer:{child.id}:{code}") if value else None
            self.s.add(row)
            updated.append(code)
        await self.s.flush()
        return updated

    async def _after_change(self, ctx: Ctx, child: Child, updated: list[str]) -> list[str]:
        """Recompute the snapshot once the intake is submitted; fact changes re-run referral rules (FR-CHD-08)."""
        if child.intake_submitted_at is None:
            return []
        before = await self.current_snapshot(child.id)
        snap = await self.recompute_snapshot(child)
        fired: list[str] = []
        fact_codes = {q.code for q in self.q.facts}
        if fact_codes & set(updated) or (before is not None and before.facts != snap.facts):
            fired = await safety.evaluate(self.s, self.settings, child, self.now(), "profile")
        await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        return fired

    async def history(self, child_id: uuid.UUID, user: User, code: str) -> list[HistoryItem]:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        question = self.q.questions.get(code)
        if question is None:
            raise problem(404, "not_found", "Not found")
        rows = await self.s.scalars(
            select(ProfileAnswer)
            .where(ProfileAnswer.child_id == child.id, ProfileAnswer.question_code == code)
            .order_by(
                ProfileAnswer.answered_at.desc(),
                ProfileAnswer.superseded_at.desc().nulls_first(),
                ProfileAnswer.id.desc(),
            )
        )
        return [
            HistoryItem(
                member_id=r.member_id,
                value=self._value(r),
                answered_at=r.answered_at,
                superseded_at=r.superseded_at,
            )
            for r in rows
            if not question.private or r.member_id == ctx.member.id
        ]

    # ---------------------------------------------------------------- snapshot / readiness
    async def _answers_by_question(self, child_id: uuid.UUID) -> dict[str, list[Answer]]:
        guardians = set(
            await self.s.scalars(
                select(Member.id).where(
                    Member.household_id.in_(select(Child.household_id).where(Child.id == child_id)),
                    Member.household_role.in_(("primary_guardian", "co_guardian")),
                )
            )
        )
        out: dict[str, list[Answer]] = defaultdict(list)
        for r in await self._current_answers(child_id):
            if r.member_id in guardians and r.question_code in self.q.questions:
                q = self.q.questions[r.question_code]
                if q.private or q.is_text:
                    continue
                out[r.question_code].append(Answer(str(r.member_id), r.answer.get("v"), r.answered_at))
        return out

    async def current_snapshot(self, child_id: uuid.UUID) -> ProfileSnapshot | None:
        return await self.s.scalar(
            select(ProfileSnapshot).where(ProfileSnapshot.child_id == child_id, ProfileSnapshot.is_current)
        )

    async def recompute_snapshot(self, child: Child) -> ProfileSnapshot:
        materials = self.q.questions["M.materials"].default or ()
        data = compute(await self._answers_by_question(child.id), default_materials=materials)
        old = await self.current_snapshot(child.id)
        if old is not None:
            old.is_current = False
            await self.s.flush()
        snap = ProfileSnapshot(
            child_id=child.id, questionnaire_version=self.q.version, computed_at=self.now()
        )
        self._fill(snap, data)
        self.s.add(snap)
        await self.s.flush()
        return snap

    @staticmethod
    def _fill(snap: ProfileSnapshot, data: SnapshotData) -> None:
        for key, value in asdict(data).items():
            if key in ("wake_time", "bed_time"):
                setattr(snap, key, time.fromisoformat(value) if value else None)
            else:
                setattr(snap, key, value)

    async def missing(self, child: Child) -> list[MissingField]:
        by_q = await self._answers_by_question(child.id)
        out: list[MissingField] = []
        for q in self.q.required:
            if not any(a.value not in (None, qn.UNKNOWN, []) for a in by_q.get(q.code, [])):
                out.append(MissingField(field=q.code, section=q.section))
        meals = await self.s.scalar(
            select(func.count()).where(TimelineBlock.child_id == child.id, TimelineBlock.block_type == "meal")
        )
        if not meals:
            out.append(MissingField(field="B.timeline_meals", section="B"))
        triggers_n = await self.s.scalar(select(func.count()).where(ScreenTrigger.child_id == child.id))
        no_triggers = any(a.value == "yes" for a in by_q.get("C.no_triggers", []))
        if not triggers_n and not no_triggers:
            out.append(MissingField(field="C.screen_triggers", section="C"))
        return out

    async def intake_status(self, child_id: uuid.UUID, user: User) -> IntakeStatusOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        rows = await self._current_answers(child.id)
        progress = []
        for section in self.q.sections:
            codes = {q.code for q in self.q.in_section(section)}
            mine = {
                r.question_code for r in rows if r.member_id == ctx.member.id and r.question_code in codes
            }
            anyone = {r.question_code for r in rows if r.question_code in codes}
            progress.append(
                SectionProgress(
                    section=section,
                    total=len(codes),
                    answered_by_me=len(mine),
                    answered_by_anyone=len(anyone),
                )
            )
        missing = await self.missing(child)
        return IntakeStatusOut(
            questionnaire_version=self.q.version,
            sections=progress,
            missing=missing,
            essential_complete=not missing,
            submitted=child.intake_submitted_at is not None,
        )

    async def submit(self, child_id: uuid.UUID, user: User) -> ProfileOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        missing = await self.missing(child)
        if missing:
            err = problem(422, "intake_incomplete", "Some essential answers are missing")
            err.extra["missing"] = [m.model_dump() for m in missing]
            raise err
        first = child.intake_submitted_at is None
        child.intake_submitted_at = self.now()
        snap = await self.recompute_snapshot(child)
        await self._derive_worst_windows(child, snap)
        fired = await safety.evaluate(self.s, self.settings, child, self.now(), "profile")
        audit.record(
            self.s,
            user.id,
            "child.intake_submit",
            ("child", child.id),
            {"first": first, "questionnaire_version": self.q.version},
            household_id=child.household_id,
            child_id=child.id,
        )
        if not first:
            await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        await self.s.commit()
        return await self._profile(ctx, child, fired)

    async def _derive_worst_windows(self, child: Child, snap: ProfileSnapshot) -> None:
        """FR-CHD-14: 30 min before meals if hunger is a trigger; before nap/bed if tiredness. Need confirmation."""
        await self.s.execute(
            delete(TimePreference).where(
                TimePreference.child_id == child.id,
                TimePreference.derived,
                TimePreference.confirmed_at.is_(None),
            )
        )
        wanted: list[tuple[int, int, int, str]] = []
        blocks = list(await self.s.scalars(select(TimelineBlock).where(TimelineBlock.child_id == child.id)))
        if "hunger" in snap.triggers:
            for b in blocks:
                if b.block_type == "meal" and b.start_min >= DERIVED_OFFSET_MIN:
                    wanted.append((_mask(b), b.start_min - DERIVED_OFFSET_MIN, b.start_min, "hungry"))
        if "tiredness" in snap.triggers:
            for b in blocks:
                if b.block_type == "nap" and b.start_min >= DERIVED_OFFSET_MIN:
                    wanted.append((_mask(b), b.start_min - DERIVED_OFFSET_MIN, b.start_min, "tired"))
            if snap.bed_time:
                bed = snap.bed_time.hour * 60 + snap.bed_time.minute
                bed -= bed % 15
                if bed >= DERIVED_OFFSET_MIN:
                    wanted.append((127, bed - DERIVED_OFFSET_MIN, bed, "tired"))
        existing = {
            (p.dow_mask, p.start_min, p.end_min, p.reason)
            for p in await self.s.scalars(select(TimePreference).where(TimePreference.child_id == child.id))
        }
        for mask, start, end, reason in wanted:
            if (mask, start, end, reason) not in existing:
                self.s.add(
                    TimePreference(
                        child_id=child.id,
                        kind="worst",
                        dow_mask=mask,
                        start_min=start,
                        end_min=end,
                        reason=reason,
                        derived=True,
                    )
                )
                existing.add((mask, start, end, reason))
        await self.s.flush()

    async def routine_ready(self, household_id: uuid.UUID) -> bool:
        from nour.modules.routines.models import RoutineProfile

        count = await self.s.scalar(
            select(func.count())
            .select_from(RoutineProfile)
            .join(Member, Member.id == RoutineProfile.member_id)
            .where(
                RoutineProfile.household_id == household_id,
                Member.plan_participant,
                Member.status.in_(("active", "removal_pending")),
            )
        )
        return bool(count)

    async def _profile(self, ctx: Ctx, child: Child, fired: list[str] | None = None) -> ProfileOut:
        snap = await self.current_snapshot(child.id)
        missing = await self.missing(child)
        ready = await self.routine_ready(child.household_id)
        snap_out: dict[str, Any] | None = None
        if snap is not None:
            snap_out = {
                "communication_level": snap.communication_level,
                "word_count_band": snap.word_count_band,
                "play_level": snap.play_level,
                "daily_living_level": snap.daily_living_level,
                "interest_tags": snap.interest_tags,
                "sensory_seeks": snap.sensory_seeks,
                "sensory_avoids": snap.sensory_avoids,
                "calming_strategies": snap.calming_strategies,
                "triggers": snap.triggers,
                "materials": snap.materials,
                "home_languages": snap.home_languages,
                "main_language": snap.main_language,
                "wake_time": hhmm(snap.wake_time),
                "bed_time": hhmm(snap.bed_time),
                "sleep_hours": snap.sleep_hours,
                "computed_at": snap.computed_at.isoformat(),
            }
            if ctx.member.is_guardian:  # sensitive facts for guardians only (§9.2)
                snap_out["facts"] = snap.facts
                snap_out["screen_min_weekday"] = snap.screen_min_weekday
                snap_out["screen_min_weekend"] = snap.screen_min_weekend
        essential = not missing and child.intake_submitted_at is not None
        return ProfileOut(
            child=self.child_out(ctx, child),
            snapshot=snap_out,
            missing=missing,
            essential_complete=essential,
            routine_ready=ready,
            can_build_plan=essential and ready and child.status == "active",
            fired_rules=fired or [],
        )

    async def profile(self, child_id: uuid.UUID, user: User) -> ProfileOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        return await self._profile(ctx, child)

    # ---------------------------------------------------------------- timeline
    async def get_timeline(self, child_id: uuid.UUID, user: User) -> TimelineOut:
        _, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        return await self._timeline_out(child)

    async def _timeline_out(self, child: Child) -> TimelineOut:
        from nour.modules.child_profile.schemas import TimelineBlockOut

        rows = await self.s.scalars(
            select(TimelineBlock)
            .where(TimelineBlock.child_id == child.id)
            .order_by(TimelineBlock.day_scope, TimelineBlock.day_of_week, TimelineBlock.start_min)
        )
        return TimelineOut(
            row_version=child.row_version,
            blocks=[
                TimelineBlockOut(
                    id=r.id,
                    day_scope=r.day_scope,
                    day_of_week=r.day_of_week,
                    start=fmt(r.start_min),
                    end=fmt(r.end_min),
                    block_type=r.block_type,
                    meal_anchor=r.meal_anchor,
                    who_usually_present=list(r.who_usually_present),
                )
                for r in rows
            ],
        )

    async def put_timeline(
        self, child_id: uuid.UUID, user: User, body: TimelineIn, if_match: int | None
    ) -> TimelineOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        self._match(child, if_match)
        member_ids = await self._member_ids(child.household_id)
        raw: list[RawBlock] = []
        for b in body.blocks:
            if any(m not in member_ids for m in b.who_usually_present):
                raise problem(422, "unknown_member", "Unknown family member")
            if b.meal_anchor and b.block_type != "meal":
                raise problem(422, "meal_anchor_only_for_meals", "Only meals have a meal name")
            scopes = [b.day_scope]
            if body.weekend_same_as_weekday and b.day_scope == "weekday":
                scopes.append("weekend")
            for scope in scopes:
                raw.append(
                    RawBlock(
                        b.start,
                        b.end,
                        b.block_type,
                        scope,
                        b.day_of_week,
                        meal_anchor=b.meal_anchor,
                        extra=tuple(str(m) for m in b.who_usually_present),
                    )
                )
        try:
            # screens happen during other things (e.g. fed with a screen), so they may overlap
            norm = normalise(raw, free_kinds=frozenset(), overlap_ok=frozenset({"screen"}))
        except BlockError as exc:
            raise problem(422, f"block_{exc.code}", "These times do not fit together") from exc
        await self.s.execute(delete(TimelineBlock).where(TimelineBlock.child_id == child.id))
        for n in norm:
            self.s.add(
                TimelineBlock(
                    child_id=child.id,
                    day_scope=n.day_scope,
                    day_of_week=n.day_of_week,
                    start_min=n.start_min,
                    end_min=n.end_min,
                    block_type=n.kind,
                    meal_anchor=n.meal_anchor,
                    who_usually_present=[uuid.UUID(x) for x in n.extra],
                )
            )
        child.row_version += 1
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "child.timeline",
            ("child", child.id),
            {"blocks": len(norm)},
            household_id=child.household_id,
            child_id=child.id,
        )
        if child.intake_submitted_at is not None:
            snap = await self.current_snapshot(child.id)
            if snap is not None:
                await self._derive_worst_windows(child, snap)
            await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        del ctx
        await self.s.commit()
        return await self._timeline_out(child)

    async def _member_ids(self, household_id: uuid.UUID) -> set[uuid.UUID]:
        return set(
            await self.s.scalars(
                select(Member.id).where(
                    Member.household_id == household_id, Member.status.in_(("active", "removal_pending"))
                )
            )
        )

    # ---------------------------------------------------------------- time preferences
    async def get_time_prefs(self, child_id: uuid.UUID, user: User) -> list[TimePrefOut]:
        _, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        return await self._prefs_out(child.id)

    async def _prefs_out(self, child_id: uuid.UUID) -> list[TimePrefOut]:
        rows = await self.s.scalars(
            select(TimePreference)
            .where(TimePreference.child_id == child_id)
            .order_by(TimePreference.kind, TimePreference.start_min)
        )
        return [
            TimePrefOut(
                id=r.id,
                kind=r.kind,
                dow_mask=r.dow_mask,
                start=fmt(r.start_min),
                end=fmt(r.end_min),
                reason=r.reason,
                derived=r.derived,
                confirmed=r.confirmed_at is not None,
            )
            for r in rows
        ]

    async def put_time_prefs(self, child_id: uuid.UUID, user: User, body: TimePrefsIn) -> list[TimePrefOut]:
        _, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        if sum(1 for i in body.items if i.kind == "best") > 3:
            raise problem(422, "too_many_best_windows", "Choose up to three best times")
        now = self.now()
        await self.s.execute(delete(TimePreference).where(TimePreference.child_id == child.id))
        for item in body.items:
            start, end = _grid_range(item.start, item.end, busy=item.kind == "worst")
            self.s.add(
                TimePreference(
                    child_id=child.id,
                    kind=item.kind,
                    dow_mask=item.dow_mask,
                    start_min=start,
                    end_min=end,
                    reason=item.reason,
                    derived=item.derived,
                    confirmed_at=now if item.confirmed else None,
                )
            )
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "child.time_preferences",
            ("child", child.id),
            {"items": len(body.items)},
            household_id=child.household_id,
            child_id=child.id,
        )
        if child.intake_submitted_at is not None:
            await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        await self.s.commit()
        return await self._prefs_out(child.id)

    # ---------------------------------------------------------------- screen triggers
    async def get_triggers(self, child_id: uuid.UUID, user: User) -> list[ScreenTriggerOut]:
        _, child = await self.child_ctx(child_id, user, Action.CHILD_READ)
        return await self._triggers_out(child.id)

    async def _triggers_out(self, child_id: uuid.UUID) -> list[ScreenTriggerOut]:
        rows = await self.s.scalars(
            select(ScreenTrigger).where(ScreenTrigger.child_id == child_id).order_by(ScreenTrigger.start_min)
        )
        return [
            ScreenTriggerOut(
                id=r.id,
                dow_mask=r.dow_mask,
                start=fmt(r.start_min),
                end=fmt(r.end_min),
                context=r.context,
                who_gives_member_id=r.who_gives_member_id,
                child_self=r.child_self,
                device=r.device,
            )
            for r in rows
        ]

    async def put_triggers(
        self, child_id: uuid.UUID, user: User, body: ScreenTriggersIn
    ) -> list[ScreenTriggerOut]:
        _, child = await self.child_ctx(child_id, user, Action.CHILD_WRITE)
        members = await self._member_ids(child.household_id)
        await self.s.execute(delete(ScreenTrigger).where(ScreenTrigger.child_id == child.id))
        for item in body.items:
            if item.who_gives_member_id is not None and item.who_gives_member_id not in members:
                raise problem(422, "unknown_member", "Unknown family member")
            start, end = _grid_range(item.start, item.end, busy=True)
            self.s.add(
                ScreenTrigger(
                    child_id=child.id,
                    dow_mask=item.dow_mask,
                    start_min=start,
                    end_min=end,
                    context=item.context,
                    who_gives_member_id=item.who_gives_member_id,
                    child_self=item.child_self,
                    device=item.device,
                )
            )
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "child.screen_triggers",
            ("child", child.id),
            {"items": len(body.items)},
            household_id=child.household_id,
            child_id=child.id,
        )
        if child.intake_submitted_at is not None:
            await triggers.replan_on_change(self.s, child.household_id, "profile_changed")
        await self.s.commit()
        return await self._triggers_out(child.id)

    # ---------------------------------------------------------------- edit suggestions (FR-CHD-13)
    async def suggest(self, child_id: uuid.UUID, user: User, body: SuggestionIn) -> SuggestionOut:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_SUGGEST)
        question = self.q.questions.get(body.question_code)
        if question is None or question.private or question.is_text:
            raise problem(422, "unknown_question", "Unknown question")
        try:
            value = qn.validate_answer(question, body.proposed_answer)
        except qn.AnswerError as exc:
            raise problem(422, f"answer_{exc.code}", "Answer not accepted") from exc
        row = EditSuggestion(
            child_id=child.id,
            suggested_by=ctx.member.id,
            question_code=question.code,
            proposed_answer={"v": value},
            note=body.note,
            created_at=self.now(),
        )
        self.s.add(row)
        await self.s.flush()
        audit.record(
            self.s,
            user.id,
            "child.suggestion",
            ("edit_suggestion", row.id),
            {"question": question.code},
            household_id=child.household_id,
            child_id=child.id,
        )
        for g in await self.s.scalars(
            select(Member).where(
                Member.household_id == child.household_id,
                Member.household_role.in_(("primary_guardian", "co_guardian")),
                Member.status == "active",
                Member.user_id.is_not(None),
            )
        ):
            assert g.user_id is not None
            notify(self.s, g.user_id, "profile_suggestion", link=f"/child?suggestion={row.id}")
        await self.s.commit()
        return _suggestion_out(row)

    async def list_suggestions(self, child_id: uuid.UUID, user: User) -> list[SuggestionOut]:
        ctx, child = await self.child_ctx(child_id, user, Action.CHILD_SUGGEST)
        stmt = select(EditSuggestion).where(EditSuggestion.child_id == child.id)
        if not ctx.member.is_guardian:
            stmt = stmt.where(EditSuggestion.suggested_by == ctx.member.id)
        rows = await self.s.scalars(stmt.order_by(EditSuggestion.created_at.desc()))
        return [_suggestion_out(r) for r in rows]

    async def decide(self, suggestion_id: uuid.UUID, user: User, body: DecisionIn) -> SuggestionOut:
        row = await self.s.get(EditSuggestion, suggestion_id)
        if row is None:
            raise problem(404, "not_found", "Not found")
        ctx, child = await self.child_ctx(row.child_id, user, Action.CHILD_WRITE)
        if row.status != "pending":
            raise problem(409, "already_decided", "Already decided")
        row.status = "approved" if body.decision == "approve" else "rejected"
        row.decided_by = ctx.member.id
        row.decided_at = self.now()
        if row.status == "approved":
            updated = await self._write_answers(ctx, child, {row.question_code: row.proposed_answer.get("v")})
            if updated:
                await self._after_change(ctx, child, updated)
        audit.record(
            self.s,
            user.id,
            f"child.suggestion_{row.status}",
            ("edit_suggestion", row.id),
            household_id=child.household_id,
            child_id=child.id,
        )
        suggester = await self.s.get(Member, row.suggested_by)
        if suggester is not None and suggester.user_id is not None:
            notify(self.s, suggester.user_id, f"suggestion_{row.status}", link="/child")
        await self.s.commit()
        return _suggestion_out(row)


# ---------------------------------------------------------------- age-out (IL-19)
async def process_age(session: AsyncSession, household: Household, now: datetime) -> bool:
    """Notice 12 weeks before 72 months; at 72 months the child is aged out (the plan ends)."""
    today = now.astimezone(ZoneInfo(household.timezone)).date()
    changed = False
    children = await session.scalars(
        select(Child).where(Child.household_id == household.id, Child.status == "active")
    )
    for child in list(children):
        if today >= agemod.turns_72_on(child.birth_year, child.birth_month):
            child.status = "aged_out"
            audit.record(
                session,
                None,
                "child.aged_out",
                ("child", child.id),
                household_id=household.id,
                child_id=child.id,
            )
            await _notify_guardians(session, household.id, "child_aged_out")
            changed = True
        elif child.age_out_notified_at is None and today >= agemod.age_out_notice_on(
            child.birth_year, child.birth_month
        ):
            child.age_out_notified_at = now
            audit.record(
                session,
                None,
                "child.age_out_notice",
                ("child", child.id),
                household_id=household.id,
                child_id=child.id,
            )
            await _notify_guardians(session, household.id, "child_age_out_notice")
            changed = True
    return changed


async def _notify_guardians(session: AsyncSession, household_id: uuid.UUID, type_: str) -> None:
    for g in await session.scalars(
        select(Member).where(
            Member.household_id == household_id,
            Member.household_role.in_(("primary_guardian", "co_guardian")),
            Member.status.in_(("active", "removal_pending")),
            Member.user_id.is_not(None),
        )
    ):
        assert g.user_id is not None
        notify(session, g.user_id, type_, link="/privacy")


def _suggestion_out(row: EditSuggestion) -> SuggestionOut:
    return SuggestionOut(
        id=row.id,
        question_code=row.question_code,
        proposed_answer=row.proposed_answer.get("v"),
        note=row.note,
        status=row.status,
        suggested_by_member_id=row.suggested_by,
        created_at=row.created_at,
    )


def _mask(block: TimelineBlock) -> int:
    if block.day_scope == "dow":
        assert block.day_of_week is not None
        return 1 << block.day_of_week
    return 96 if block.day_scope == "weekend" else 31


def _grid_range(start: str, end: str, *, busy: bool) -> tuple[int, int]:
    from nour.modules.routines.grid import round_busy, round_free

    s, e = parse_hhmm(start), parse_hhmm(end)
    if e <= s:
        raise problem(422, "block_invalid_range", "End must be after start")
    rounded = round_busy((s, e)) if busy else round_free((s, e))
    if rounded is None:
        raise problem(422, "block_too_short", "Too short")
    return rounded
