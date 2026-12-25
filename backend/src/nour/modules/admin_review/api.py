"""Admin/reviewer API (M16). Staff with a verified second step only.

Nothing here can read a family's data (FR-ADM-06): answers are content items, settings, staff actions and plain counts.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import Integer, cast, delete, func, select

from nour.content.library import Library, read_yaml
from nour.core import audit
from nour.core.auth import Actor, StaffDep
from nour.core.deps import ClockDep, LimiterDep, SessionDep, SettingsDep
from nour.modules.admin_review.config import KEYS, ConfigChange, current
from nour.modules.assistant.models import AiRun, ChatMessage
from nour.modules.audit.models import AuditLog
from nour.modules.child_profile.models import Child
from nour.modules.household.models import Household
from nour.modules.household.service import problem
from nour.modules.identity.models import STAFF_ROLES, User
from nour.modules.planner.models import Attempt, ContentSwitch, Plan
from nour.modules.planner.service import PlanService
from nour.modules.safety import service as safety
from nour.modules.safety.models import ReferralEvent, SafetyEvent

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
REPORT = Path(__file__).parents[4] / "eval" / "reports" / "latest.json"


async def admin_actor(actor: StaffDep) -> Actor:
    if actor.user.platform_role != "admin":
        raise problem(403, "admin_only", "Only an admin can do this")
    return actor


AdminDep = Annotated[Actor, Depends(admin_actor)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WhoAmI(BaseModel):
    role: str
    mfa: bool


class ReasonIn(_In):
    reason: str = Field(min_length=3, max_length=200)


class ConfigIn(ReasonIn):
    value: StrictBool | StrictInt


class ReviewIn(_In):
    file: str = Field(max_length=80)
    decision: Literal["approved", "changes_needed"]
    reviewer: str = Field(min_length=3, max_length=80)
    qualification: str = Field(min_length=2, max_length=80)
    note: str = Field(default="", max_length=500)


@router.get("/whoami", response_model=WhoAmI)
async def whoami(actor: StaffDep) -> WhoAmI:
    return WhoAmI(role=actor.user.platform_role, mfa=actor.mfa)


@router.get("/overview")
async def overview(actor: StaffDep, s: SessionDep, settings: SettingsDep, clock: ClockDep) -> dict[str, Any]:
    """Counts only. Groups smaller than five are shown as "<5" so nobody can be singled out."""
    now = clock.now()
    week = now - timedelta(days=7)

    async def groups(col: Any, *where: Any) -> dict[str, int | str]:
        rows = await s.execute(select(col, func.count()).where(*where).group_by(col).order_by(col))
        return {str(k): n if n >= 5 else "<5" for k, n in rows.all() if k is not None}

    async def total(model: Any, *where: Any) -> int | str:
        n = await s.scalar(select(func.count()).select_from(model).where(*where)) or 0
        return n if n >= 5 or n == 0 else "<5"

    runs = await s.execute(
        select(AiRun.provider, func.count(), func.sum(cast(AiRun.status != "ok", Integer)),
               func.sum(AiRun.tokens_in + AiRun.tokens_out), func.avg(AiRun.latency_ms))
        .where(AiRun.created_at > now - timedelta(days=1)).group_by(AiRun.provider)
    )  # fmt: skip
    usage = [
        {
            "provider": p,
            "calls": n,
            "errors": int(bad or 0),
            "tokens": int(tok or 0),
            "avg_ms": round(ms or 0),
        }
        for p, n, bad, tok, ms in runs.all()
    ]
    cap = int((await current(s))["ai.daily_call_cap"])
    calls = sum(int(u["calls"]) for u in usage)
    lib = safety.content(settings)
    listed = len(lib.directory["entries"])
    return {
        "households": await total(Household, Household.status == "active"),
        "children": await total(Child, Child.status == "active"),
        "active_plans": await total(Plan, Plan.status == "active"),
        "sessions_7d": await total(Attempt, Attempt.date >= week.date()),
        "assistant_7d": await groups(ChatMessage.safety_outcome, ChatMessage.role == "assistant", ChatMessage.created_at > week),
        "ratings_7d": await groups(ChatMessage.rating, ChatMessage.created_at > week),
        "safety_7d": await groups(SafetyEvent.protocol, SafetyEvent.created_at > week),
        "referrals_open": await groups(ReferralEvent.tier, ReferralEvent.status.in_(("new", "seen", "acknowledged"))),
        "ai_usage_24h": usage, "ai_calls": calls, "ai_cap": cap, "ai_alert": calls >= 0.8 * cap,
        "directory": {"listed": listed, "verified": len(safety.directory(lib, now.date()))},
        "videos_to_check": sum(a.youtube is not None for a in lib.activities.values()),
        "content_version": lib.version,
    }  # fmt: skip


def _items(lib: Library, off: dict[str, str]) -> list[dict[str, Any]]:
    rows = [("activity", a.slug, a.get("en")[0]) for a in lib.activities.values()]
    rows += [("strategy", x.slug, x.get("en")[0]) for x in lib.strategies.values()]
    rows += [("guide", d.slug, d.title["en"]) for d in lib.documents.values()]
    return [{"slug": slug, "kind": kind, "title": title, "off": off.get(slug)} for kind, slug, title in rows]


@router.get("/content")
async def content(actor: StaffDep, s: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    lib = safety.content(settings)
    off = {r.slug: r.reason for r in await s.scalars(select(ContentSwitch))}
    files = []
    root = settings.content_path
    for path in sorted(root.rglob("*.yaml")):
        data = read_yaml(path)
        files.append(
            {
                "file": path.relative_to(root).as_posix(),
                "version": data.get("version"),
                "review_status": data.get("review_status", "not_clinical"),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:16],
            }
        )
    return {"files": files, "items": _items(lib, off)}


@router.post("/content/review-record")
async def review_record(
    body: ReviewIn, actor: StaffDep, s: SessionDep, settings: SettingsDep, clock: ClockDep
) -> dict[str, str]:
    """Makes the record a reviewer commits next to the content. Nothing is approved in the database (content-as-code)."""
    if actor.user.platform_role not in ("clinical_reviewer", "translator"):
        raise problem(403, "reviewer_only", "Only a reviewer can sign a review")
    root = settings.content_path.resolve()
    path = (root / body.file).resolve()
    if not path.is_relative_to(root) or path.suffix != ".yaml" or not path.is_file():
        raise problem(404, "not_found", "Not found")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    record = {
        "file": body.file, "sha256": digest, "decision": body.decision, "reviewer": body.reviewer,
        "qualification": body.qualification, "role": actor.user.platform_role, "date": clock.now().date().isoformat(),
        "note": body.note,
    }  # fmt: skip
    audit.record(
        s, actor.id, "content.review", ("content", None), {"file": body.file, "decision": body.decision}
    )
    await s.commit()
    name = f"content/reviews/{body.file.removesuffix('.yaml').replace('/', '-')}-{digest[:8]}.yaml"
    return {"path": name, "text": yaml.safe_dump(record, allow_unicode=True, sort_keys=False)}


@router.post("/content/{slug}/disable")
async def switch_off(
    slug: str, body: ReasonIn, actor: StaffDep, s: SessionDep, settings: SettingsDep, clock: ClockDep, limiter: LimiterDep
) -> dict[str, int]:  # fmt: skip
    """Any staff member may withdraw an item at once; only an admin brings it back."""
    if slug in safety.content(settings).documents:
        await s.merge(ContentSwitch(slug=slug, reason=body.reason, disabled_by=actor.id))
        audit.record(s, actor.id, "content.switch_off", ("content", None), {"slug": slug})
        await s.commit()
        return {"slots": 0}
    return {"slots": await PlanService(s, settings, clock, limiter).switch_off(slug, actor.user, body.reason)}


@router.post("/content/{slug}/enable", status_code=204)
async def switch_on(slug: str, body: ReasonIn, actor: AdminDep, s: SessionDep) -> None:
    done = await s.scalar(
        delete(ContentSwitch).where(ContentSwitch.slug == slug).returning(ContentSwitch.slug)
    )
    if done is None:
        raise problem(404, "not_found", "Not found")
    audit.record(s, actor.id, "content.switch_on", ("content", None), {"slug": slug, "reason": body.reason})
    await s.commit()


@router.get("/config")
async def get_config(actor: StaffDep, s: SessionDep) -> dict[str, Any]:
    values = await current(s)
    history = await s.scalars(select(ConfigChange).order_by(ConfigChange.id.desc()).limit(30))
    return {
        "values": [
            {"key": k, "value": values[k], "default": spec.default, "low": spec.low, "high": spec.high}
            for k, spec in KEYS.items()
        ],
        "history": [
            {"key": h.key, "value": h.value, "reason": h.reason, "by": h.changed_by, "at": h.changed_at.isoformat()}
            for h in history
        ],
    }  # fmt: skip


@router.put("/config/{key}")
async def put_config(key: str, body: ConfigIn, actor: AdminDep, s: SessionDep) -> dict[str, Any]:
    if key not in KEYS:
        raise problem(404, "not_found", "Not found")
    if not KEYS[key].valid(body.value):
        raise problem(422, "out_of_range", "This value is not allowed")
    s.add(ConfigChange(key=key, value=body.value, reason=body.reason, changed_by=actor.user.display_name))
    audit.record(s, actor.id, "config.change", ("config", None), {"key": key, "value": body.value})
    await s.commit()
    return {"key": key, "value": body.value}


@router.get("/audit")
async def staff_actions(actor: AdminDep, s: SessionDep) -> list[dict[str, Any]]:
    """What staff did. Actions of families are never listed here."""
    rows = await s.execute(
        select(AuditLog, User.display_name).join(User, User.id == AuditLog.actor_user_id)
        .where(User.platform_role.in_(STAFF_ROLES), AuditLog.household_id.is_(None))
        .order_by(AuditLog.id.desc()).limit(100)
    )  # fmt: skip
    return [
        {"at": a.occurred_at.isoformat(), "by": name, "action": a.action, "changes": a.changes}
        for a, name in rows.all()
    ]


@router.get("/eval")
async def latest_eval(actor: StaffDep) -> dict[str, Any]:
    """The last evaluation run, with its synthetic question-and-answer samples (never a family's chat)."""
    if not REPORT.is_file():
        return {"metrics": [], "samples": [], "date": None}
    data: dict[str, Any] = json.loads(REPORT.read_text(encoding="utf-8"))
    return data
