"""Central place that mounts every module router (keeps main.py small)."""

from __future__ import annotations

from fastapi import FastAPI


def include_routes(app: FastAPI) -> None:
    from nour import lifecycle
    from nour.modules.admin_review.api import router as admin_router
    from nour.modules.assistant.api import router as assistant_router
    from nour.modules.child_profile.api import router as child_router
    from nour.modules.district.api import router as district_router
    from nour.modules.household.api import router as household_router
    from nour.modules.identity.api import router as identity_router
    from nour.modules.memory.api import router as memory_router
    from nour.modules.notifications.api import router as notifications_router
    from nour.modules.routines.api import router as routines_router
    from nour.modules.safety.api import router as safety_router
    from nour.modules.sessions.api import router as sessions_router

    app.include_router(identity_router)
    app.include_router(household_router)
    app.include_router(child_router)
    app.include_router(routines_router)
    app.include_router(safety_router)
    app.include_router(sessions_router)
    app.include_router(assistant_router)
    app.include_router(memory_router)
    app.include_router(notifications_router)
    lifecycle.register()
    app.include_router(admin_router)
    app.include_router(district_router)
