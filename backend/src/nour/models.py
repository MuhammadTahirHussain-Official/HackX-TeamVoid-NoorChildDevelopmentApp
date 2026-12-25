"""Imports every module's ORM models so Base.metadata is complete (Alembic, tests)."""

from __future__ import annotations

import importlib

MODEL_MODULES: list[str] = [
    "nour.modules.identity.models",
    "nour.modules.household.models",
    "nour.modules.audit.models",
    "nour.modules.notifications.models",
    "nour.modules.child_profile.models",
    "nour.modules.routines.models",
    "nour.modules.safety.models",
    "nour.modules.planner.models",
    "nour.modules.assistant.models",
    "nour.modules.memory.models",
    "nour.modules.admin_review.config",
    "nour.modules.district.models",
]


def load_all_models() -> None:
    for name in MODEL_MODULES:
        importlib.import_module(name)
