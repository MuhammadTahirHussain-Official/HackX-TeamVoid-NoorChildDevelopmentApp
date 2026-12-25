"""Job registry: modules register their procrastinate tasks by importing here."""

from __future__ import annotations

from nour.modules.district import jobs as district_jobs  # noqa: F401  (monthly district reports)
from nour.modules.household import jobs as household_jobs  # noqa: F401  (registers periodic job)
from nour.modules.memory import jobs as memory_jobs  # noqa: F401  (monthly look back, local model only)
from nour.modules.notifications import jobs as notification_jobs  # noqa: F401  (delivery, nudges, purge)
from nour.modules.planner import jobs as planner_jobs  # noqa: F401  (plan runs, weekly cycle, reminders)
