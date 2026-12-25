"""Re-plan triggers (§10.5): a change queues a run for the rest of the week; the result is only a proposal."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.modules.child_profile.models import Child
from nour.modules.planner.models import Plan, PlanRun


async def replan_on_change(session: AsyncSession, household_id: uuid.UUID, reason: str) -> bool:
    """Queue a re-plan when the family has a running plan. The worker's sweep picks it up within a minute."""
    plan = await session.scalar(
        select(Plan)
        .join(Child, Child.id == Plan.child_id)
        .where(Plan.household_id == household_id, Plan.status == "active", Child.status == "active")
        .order_by(Plan.week_start.desc())
        .limit(1)
    )
    if plan is None:
        return False
    busy = await session.scalar(
        select(PlanRun.id).where(PlanRun.child_id == plan.child_id, PlanRun.status.in_(("queued", "running")))
    )
    if busy is not None:
        return False
    session.add(
        PlanRun(
            child_id=plan.child_id, household_id=household_id, week_start=plan.week_start, trigger=reason,
            diagnostics={"light": plan.mode == "light"},
        )
    )  # fmt: skip
    return True
