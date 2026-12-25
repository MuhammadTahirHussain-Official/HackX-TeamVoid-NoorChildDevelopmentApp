"""PlannerInput contract (§10.4): the only data the pure planner engine sees. No names, no busy-block details.

Times are household-local "HH:MM" on the 15-minute grid; `dow` 0 = Monday; `dow_mask` bit 0 = Monday.
The planner answers with a PlannerOutput (below).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

GRID_RE = re.compile(r"^(?:[01]\d|2[0-3]):(?:00|15|30|45)$|^24:00$")


def _on_grid(v: str) -> str:
    if not GRID_RE.match(v):
        raise ValueError(f"{v!r} is not on the 15-minute grid")
    return v


GridTime = Annotated[str, AfterValidator(_on_grid)]
DowMask = Annotated[int, Field(ge=1, le=127)]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Meta(_M):
    run_id: str
    planner_version: str
    ruleset_version: str
    catalogue_version: str
    week_start: date
    programme_week: int = Field(ge=1, le=12)
    seed: int = Field(ge=0, lt=2**31)
    first_day_from: str = "00:00"  # nothing earlier on the first planned day: that part of today is over
    trigger: Literal[
        "onboarding",
        "weekly",
        "availability_changed",
        "profile_changed",
        "suggestion_accepted",
        "proposal_accepted",
        "light_mode",
        "month_review",
        "manual",
    ]


class HouseholdIn(_M):
    household_type: Literal["two_parent", "single_parent", "joint_family"]
    parent_abroad: bool
    timezone: str
    observes_ramadan: bool
    mode: Literal["normal", "light", "holiday", "occasion"] = "normal"
    light_mode_days: list[date] = []
    distress_level: Literal[0, 1, 2] = 0


class TimeRange(_M):
    dow_mask: DowMask
    start: GridTime
    end: GridTime


class Meal(TimeRange):
    anchor: Literal["breakfast", "lunch", "dinner", "snack"] | None = None


class AwayBlock(TimeRange):
    kind: Literal["daycare", "school", "madrassa", "therapy", "visit"]


class Worst(TimeRange):
    reason: str


class SensoryAvoid(_M):
    tag: str
    strength: Literal["mild", "strong"]


class ScreenTriggerIn(_M):
    trigger_id: str
    dow_mask: DowMask
    start: GridTime
    end: GridTime
    context: str
    who_gives_member_ref: str | None = None
    child_self: bool = False


class ChildIn(_M):
    child_ref: str
    age_months: int = Field(ge=18, le=71)
    age_band: Literal["18-23", "24-35", "36-47", "48-71"]
    communication_level: int = Field(ge=0, le=4)
    word_count_band: str | None = None
    play_level: int = Field(ge=1, le=3)
    daily_living_level: int = Field(ge=1, le=3)
    wake_time: GridTime
    bed_time: GridTime
    naps: list[TimeRange] = []
    meals: list[Meal] = []
    away_blocks: list[AwayBlock] = []
    best_windows: list[TimeRange] = []
    worst_windows: list[Worst] = []
    interests: list[str]
    sensory_seeks: list[str] = []
    sensory_avoids: list[SensoryAvoid] = []
    calming_strategies: list[str] = []
    materials_at_home: list[str] = []
    screen_baseline_min_per_day: int = Field(ge=0)
    screen_triggers: list[ScreenTriggerIn] = []
    screen_plan_step: int = Field(ge=0, le=4, default=0)
    in_therapy: bool = False
    referral_presentation: Literal["none", "show_banner", "pin_banner"] = "none"


class GoalIn(_M):
    goal_code: str
    domain: str
    priority: int
    level: int = Field(ge=1, le=3)
    anchor_activity_ids: list[str] = []


class MemberWindow(_M):
    date: date
    start: GridTime
    end: GridTime
    kind: Literal["free", "flexible", "already_with_child"]
    can_include_child: bool = False
    energy: Literal["low", "medium", "high"] | None = None


class LeisureWindow(_M):
    date: date
    start: GridTime
    end: GridTime


class MemberIn(_M):
    member_ref: str
    household_role: Literal["primary_guardian", "co_guardian", "caregiver"]
    account_state: Literal["active", "proxy", "offline"]
    relationship: str
    is_16_plus: bool
    can_run: list[str]
    employment: str
    plan_participant: bool
    routine_source: Literal["self", "estimated_by_other", "template"]
    windows: list[MemberWindow]
    leisure_screen_windows: list[LeisureWindow] = []
    prefers_domains: list[str] = []
    preferred_activity_types: list[str] = []
    max_sessions_per_day_override: int | None = None
    realistic_minutes_per_day: int = Field(ge=0, le=240)


class RoutineAnchor(_M):
    anchor_id: str
    dow_mask: DowMask
    time: GridTime
    type: Literal[
        "breakfast", "lunch", "dinner", "bath", "dressing", "bedtime", "travel", "chores", "prayer_gathering"
    ]
    who_usually_present: list[str] = []


class ExceptionIn(_M):
    date_from: date
    date_to: date
    member_ref: str | None
    kind: str
    availability_factor: float = Field(ge=0, le=1)


class PlannerInput(_M):
    meta: Meta
    household: HouseholdIn
    child: ChildIn
    goals: list[GoalIn] = []
    members: list[MemberIn] = Field(min_length=1)
    routine_anchors: list[RoutineAnchor] = []
    exceptions: list[ExceptionIn] = []
    catalogue: list[dict[str, Any]] = []
    history: dict[str, Any] = {}
    previous_week: dict[str, Any] | None = None
    accepted_suggestions: list[dict[str, Any]] = []
    accepted_proposals: list[dict[str, Any]] = []
    rules: dict[str, Any] = {}


class SlotOut(_M):
    date: date
    start: GridTime
    minutes: int
    reserved_ticks: int
    slot_kind: str
    domain: str
    member_refs: list[str] = Field(min_length=1, max_length=2)
    activity_id: str | None
    level: int = Field(ge=1, le=3)
    alternatives: list[str] = []
    replaces_trigger_id: str | None = None
    reasons: list[dict[str, Any]] = []


class MomentOut(_M):
    date: date
    start: GridTime
    anchor_type: str
    member_refs: list[str]
    strategy_id: str


class SuggestionOut(_M):
    code: str
    member_ref: str  # shown to this adult only (D-07)
    dow_mask: DowMask
    start: GridTime
    end: GridTime
    gain_sessions: int


class PlannerOutput(_M):
    status: Literal["OPTIMAL", "FEASIBLE", "GREEDY_BETTER", "GREEDY_FALLBACK", "INPUT_INVALID"]
    objective: int
    greedy_objective: int
    gap_pct: float
    solve_ms: int
    slots: list[SlotOut]
    routine_moments: list[MomentOut]
    minutes_by_member: dict[str, dict[str, int]]
    time_short: bool
    suggestions: list[SuggestionOut]
    checker_notes: list[str] = []
