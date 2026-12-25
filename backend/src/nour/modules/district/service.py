"""District Insight Agent: code counts, a model only words the summary, and a reviewer decides if anybody may read it.

Only families whose every guardian with an account said yes are counted. Nothing is ever sent anywhere by itself.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from nour.ai.agent import AgentFailed, run_agent
from nour.ai.gateway import AIGateway, Run
from nour.config import Settings
from nour.content.library import claim_scanner, read_yaml
from nour.core import audit
from nour.core.clock import Clock
from nour.core.placeholders import Scrubber
from nour.modules.assistant.models import AiRun
from nour.modules.assistant.service import prompt
from nour.modules.child_profile import age as agemod
from nour.modules.child_profile.models import Child, ProfileAnswer, ProfileSnapshot
from nour.modules.district.models import DistrictReport
from nour.modules.district.privacy import cell, rounded, split
from nour.modules.household.models import GUARDIAN_ROLES, Consent, Household, Member
from nour.modules.household.service import LIVE, problem
from nour.modules.identity.models import OFFICER, User
from nour.modules.planner.models import Attempt, Plan, PlanSlot
from nour.modules.planner.service import MOMENT
from nour.modules.safety import service as safety
from nour.modules.safety.models import DailyLog

CONSENT = "district_insights"
NEEDS = (
    "talking",
    "playing_with_others",
    "behaviour",
    "sleep",
    "eating",
    "toilet",
    "screen_time",
    "independence",
)
AGES = ("24-35", "36-47", "48-59", "60-71")
SERVICES = ("developmental_paediatrics", "speech_therapy", "audiology")
ACTIVE_MIN = 4  # activities in the month that count a family as taking part
AGENT_SECONDS = 60
BACK = 12  # months


def month_of(day: date) -> date:
    return day.replace(day=1)


def before(month: date) -> date:
    return month_of(month - timedelta(days=1))


class DistrictService:
    def __init__(self, session: AsyncSession, settings: Settings, clock: Clock, gateway: AIGateway) -> None:
        self.s, self.settings, self.clock, self.gateway = session, settings, clock, gateway
        self.rules = read_yaml(settings.content_path / "rules" / "district.yaml")
        self.least, self.step = int(self.rules["min_group"]), int(self.rules["round_to"])

    @property
    def this_month(self) -> date:
        return month_of(self.clock.now().astimezone(ZoneInfo("Asia/Karachi")).date())

    # ------------------------------------------------------------------ who is counted
    async def agreed(self, city: str) -> list[uuid.UUID]:
        """Households where every guardian with an account agreed (equal guardians, D-03)."""
        latest = (
            select(Consent.household_id, Consent.user_id, Consent.granted).where(Consent.consent_type == CONSENT)
            .order_by(Consent.household_id, Consent.user_id, Consent.decided_at.desc(), Consent.recorded_at.desc())
            .ext(distinct_on(Consent.household_id, Consent.user_id)).subquery()
        )  # fmt: skip
        rows = await self.s.execute(
            select(Member.household_id).join(Household, Household.id == Member.household_id)
            .outerjoin(latest, (latest.c.household_id == Member.household_id) & (latest.c.user_id == Member.user_id))
            .where(Household.city_code == city, Household.status == "active", Member.status.in_(LIVE),
                   Member.household_role.in_(GUARDIAN_ROLES), Member.user_id.is_not(None))
            .group_by(Member.household_id).having(func.bool_and(func.coalesce(latest.c.granted, False)))
        )  # fmt: skip
        return [r[0] for r in rows.all()]

    # ------------------------------------------------------------------ numbers
    async def measure(self, city: str, month: date) -> dict[str, Any] | None:
        """None when too few families agreed. Exact counts never leave this function."""
        homes = await self.agreed(city)
        end = month_of(month + timedelta(days=32))
        kids = list(
            await self.s.scalars(
                select(Child).where(
                    Child.household_id.in_(homes), Child.status == "active", Child.intake_submitted_at.is_not(None)
                )
            )
        )  # fmt: skip
        families = {k.household_id for k in kids}
        if len(families) < self.least:
            return None
        ids = [k.id for k in kids]
        ages = Counter({a: 0 for a in AGES})
        for k in kids:
            months = agemod.age_months(k.birth_year, k.birth_month, end - timedelta(days=1))
            ages[AGES[max(0, min(len(AGES) - 1, months // 12 - 2))]] += 1

        answers: dict[str, dict[uuid.UUID, set[str]]] = defaultdict(lambda: defaultdict(set))
        for a in await self.s.scalars(
            select(ProfileAnswer).where(
                ProfileAnswer.child_id.in_(ids), ProfileAnswer.superseded_at.is_(None),
                ProfileAnswer.question_code.in_(("L.top_concerns", "K.assessment_status", "K.hearing_tested")),
            )
        ):  # fmt: skip
            value = a.answer.get("v")
            answers[a.question_code][a.child_id] |= set(value) if isinstance(value, list) else {str(value)}

        def share(question: str, options: Sequence[str]) -> list[dict[str, Any]]:
            told = answers[question]
            return [
                {"key": o, **cell(sum(o in v for v in told.values()), len(told), self.least, self.step)}
                for o in options
            ]

        worried = sum(
            bool(v & {"concern_no_assessment", "waiting"}) for v in answers["K.assessment_status"].values()
        )
        checks = [
            {"key": "not_assessed", **cell(worried, len(answers["K.assessment_status"]), self.least, self.step)},
            share("K.hearing_tested", ("no",))[0] | {"key": "hearing_not_tested"},
        ]  # fmt: skip
        lib = safety.content(self.settings)
        name = str(self.rules["cities"][city])
        near = safety.directory(lib, self.clock.now().date(), city=name)
        return {
            "min_group": self.least,
            "families": rounded(len(families), self.step),
            "children": rounded(len(kids), self.step),
            "ages": split(ages, self.least, self.step),
            "needs": share("L.top_concerns", NEEDS),
            "checks": checks,
            "activity": await self._activity(ids, month, end),
            "screen": await self._screen(ids, month, end),
            "services": [{"key": t, "n": sum(e["type"] == t for e in near)} for t in SERVICES],
        }

    async def _activity(self, ids: list[uuid.UUID], month: date, end: date) -> dict[str, Any]:
        """Averages of families, so one very busy family cannot shape the number. No list, no ranking."""
        rows = await self.s.execute(
            select(PlanSlot.child_id, func.count(), func.count().filter(PlanSlot.status.in_(("done", "partly_done"))))
            .join(Plan, Plan.id == PlanSlot.plan_id)
            .where(PlanSlot.child_id.in_(ids), PlanSlot.date >= month, PlanSlot.date < end, PlanSlot.slot_kind != MOMENT,
                   PlanSlot.status != "replaced", Plan.status.in_(("active", "archived")), Plan.paused_at.is_(None))
            .group_by(PlanSlot.child_id)
        )  # fmt: skip
        plans = [(planned, done) for _, planned, done in rows.all()]
        if len(plans) < self.least:
            return {"hidden": True}
        weeks = (end - month).days / 7
        out: dict[str, Any] = {
            "completed_pct": rounded(100 * sum(d / p for p, d in plans) / len(plans)),
            "per_week": rounded(sum(d for _, d in plans) / len(plans) / weeks, 0.5),
            "taking_part": cell(sum(d >= ACTIVE_MIN for _, d in plans), len(plans), self.least, self.step),
        }
        liked = await self.s.execute(
            select(Attempt.child_id, func.count(), func.count().filter(Attempt.response.in_(("engaged", "partly_engaged"))))
            .where(Attempt.child_id.in_(ids), Attempt.date >= month, Attempt.date < end, Attempt.response != "did_not_happen")
            .group_by(Attempt.child_id)
        )  # fmt: skip
        tries = [good / n for _, n, good in liked.all()]
        if len(tries) >= self.least:
            out["joined_in_pct"] = rounded(100 * sum(tries) / len(tries))
        return out

    async def _screen(self, ids: list[uuid.UUID], month: date, end: date) -> dict[str, Any]:
        rows = await self.s.execute(
            select(ProfileSnapshot.child_id, func.max(ProfileSnapshot.screen_min_weekday), func.avg(DailyLog.screen_minutes))
            .join(DailyLog, DailyLog.child_id == ProfileSnapshot.child_id)
            .where(ProfileSnapshot.child_id.in_(ids), ProfileSnapshot.is_current, ProfileSnapshot.screen_min_weekday.is_not(None),
                   DailyLog.log_date >= month, DailyLog.log_date < end, DailyLog.screen_minutes.is_not(None))
            .group_by(ProfileSnapshot.child_id)
        )  # fmt: skip
        logs = [(int(a or 0), float(b)) for _, a, b in rows.all()]
        if len(logs) < self.least:
            return {"hidden": True}
        return {
            "start": rounded(sum(a for a, _ in logs) / len(logs)),
            "now": rounded(sum(b for _, b in logs) / len(logs)),
        }

    # ------------------------------------------------------------------ making a report
    async def create(self, city: str, month: date, by: User | None) -> DistrictReport:
        if city not in self.rules["cities"]:
            raise problem(422, "unknown_district", "Please choose a district from the list")
        first = self.this_month
        if not date(first.year - BACK // 12, first.month, 1) <= month < first or month.day != 1:
            raise problem(422, "month_not_finished", "Please choose a finished month of the last year")
        await self.s.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"district:{city}:{month}"))))
        report = await self.s.scalar(
            select(DistrictReport).where(DistrictReport.city_code == city, DistrictReport.month == month)
        )
        if report is None:
            metrics = await self.measure(city, month)
            if metrics is None:
                raise problem(
                    409, "too_few_families", "Too few families in this district have agreed to share"
                )
            report = DistrictReport(id=uuid.uuid4(), city_code=city, month=month, metrics=metrics)
            self.s.add(report)
        elif report.status != "rejected":
            raise problem(409, "report_exists", "This report already exists")
        # A refused report gets new words but keeps its numbers: comparing two counts could reveal one family.
        report.status, report.reviewed_by, report.reviewed_at, report.note = "draft", None, None, None
        report.summary, report.steps = await self._write(report)
        audit.record(
            self.s, by.id if by else None, "district.create", ("district_report", report.id),
            {"city": city, "month": month.isoformat()},
        )  # fmt: skip
        await self.s.commit()
        return report

    def _possible_steps(self, metrics: dict[str, Any]) -> dict[str, str]:
        """Fixed list, filtered by how common the need is. Most common first."""
        found = []
        for st in self.rules["steps"]:
            part, key = st["from"].split(".")
            pct = next((c.get("pct", 0) for c in metrics[part] if c["key"] == key), 0)
            if pct >= st["min_pct"]:
                found.append((-pct, st["code"], st["text"]))
        return {code: text for _, code, text in sorted(found)}

    async def _write(self, report: DistrictReport) -> tuple[str | None, list[str]]:
        steps = self._possible_steps(report.metrics)
        runs: list[Run] = []
        try:
            return await asyncio.wait_for(self._ask_model(report, steps, runs), AGENT_SECONDS)
        except (AgentFailed, TimeoutError):
            return None, list(steps)[:3]
        finally:
            self.s.add_all(AiRun(**vars(r), created_at=self.clock.now()) for r in runs)

    async def _ask_model(
        self, report: DistrictReport, steps: dict[str, str], runs: list[Run]
    ) -> tuple[str, list[str]]:
        m = report.metrics
        parts: dict[str, Any] = {
            "people": {k: m[k] for k in ("families", "children", "ages")},
            "needs": m["needs"], "checks": m["checks"], "activity": m["activity"],
            "screen_minutes_a_day": m["screen"], "verified_services_in_the_district": m["services"],
        }  # fmt: skip
        last = await self.s.scalar(
            select(DistrictReport.metrics).where(
                DistrictReport.city_code == report.city_code, DistrictReport.month == before(report.month),
                DistrictReport.status == "approved",
            )
        )  # fmt: skip
        old = (
            {k: last[k] for k in ("families", "activity", "screen")}
            if last
            else {"note": "no earlier report"}
        )
        facts = json.dumps([parts, old], ensure_ascii=False)
        known = set(re.findall(r"\d+(?:\.\d+)?", facts)) | {str(report.month.year)}
        banned = re.compile("|".join(rf"\b(?:{b})\b" for b in self.rules["banned"]), re.I)
        scanner = claim_scanner(self.settings.content_path)

        def finish(reply: dict[str, Any]) -> tuple[str, list[str]]:
            text, chosen = str(reply["summary"]).strip(), list(reply["steps"])
            if not 40 <= len(text) <= 900:
                raise ValueError("the summary must have three to five short sentences")
            if extra := set(re.findall(r"\d+(?:\.\d+)?", text)) - known:
                raise ValueError(f"these numbers are not in the report: {sorted(extra)}")
            if banned.search(text) or scanner.scan(text):
                raise ValueError("the summary uses words that are not allowed")
            if len(chosen) > 3 or not set(chosen) <= set(steps) or (steps and not chosen):
                raise ValueError("choose one to three step codes from the list")
            return text, list(dict.fromkeys(chosen))

        listed = "\n".join(f"{code}: {text}" for code, text in steps.items()) or "(none: use an empty list)"
        return await run_agent(
            self.gateway, "district", prompt("district", PARTS=", ".join(parts), STEPS=listed),
            f"Write the report for {self.rules['cities'][report.city_code]}, {report.month:%B %Y}.",
            {"section": lambda name: parts.get(name, parts), "last_month": lambda _: old}, finish,
            data_class="fictional" if self.settings.app_env != "pilot" else "pilot_real", scrubber=Scrubber({}),
            log=runs, check=prompt("district_check", FACTS=facts),
        )  # fmt: skip

    async def monthly(self) -> int:
        """Last month's report for every district with enough families. All stay drafts until a reviewer reads them."""
        month, made = before(self.this_month), 0
        for city in self.rules["cities"]:
            done = await self.s.scalar(
                select(DistrictReport.id).where(
                    DistrictReport.city_code == city, DistrictReport.month == month
                )
            )
            if done is None and len(await self.agreed(city)) >= self.least:
                try:
                    await self.create(city, month, None)
                    made += 1
                except Exception as e:
                    await self.s.rollback()
                    if getattr(e, "code", "") != "too_few_families":
                        raise
        return made

    # ------------------------------------------------------------------ reading and reviewing
    async def reports(self, reader: User) -> list[dict[str, Any]]:
        """The outside partner sees approved reports only."""
        query = (
            select(DistrictReport).order_by(DistrictReport.month.desc(), DistrictReport.city_code).limit(200)
        )
        officer = reader.platform_role == OFFICER
        if officer:
            query = query.where(DistrictReport.status == "approved")
        rows = [self.out(r, officer) for r in await self.s.scalars(query)]
        audit.record(self.s, reader.id, "district.read", ("district_report", None), {"reports": len(rows)})
        await self.s.commit()
        return rows

    @staticmethod
    def out(r: DistrictReport, officer: bool = False) -> dict[str, Any]:
        data = {
            "id": str(r.id), "city_code": r.city_code, "month": r.month.isoformat(), "status": r.status,
            "metrics": r.metrics, "summary": r.summary, "steps": r.steps, "sample": True,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        }  # fmt: skip
        return data if officer else data | {"note": r.note}

    async def review(self, rid: uuid.UUID, by: User, decision: str, note: str) -> DistrictReport:
        r = await self.s.scalar(select(DistrictReport).where(DistrictReport.id == rid).with_for_update())
        if r is None:
            raise problem(404, "not_found", "Not found")
        if r.status != "draft":
            raise problem(409, "already_decided", "This report was already reviewed")
        r.status, r.reviewed_by, r.reviewed_at, r.note = decision, by.id, self.clock.now(), note or None
        audit.record(self.s, by.id, "district.review", ("district_report", r.id), {"decision": decision})
        await self.s.commit()
        return r
