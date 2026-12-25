"""Session logging input (D-21 scales)."""

from __future__ import annotations

import uuid
from datetime import date as date_
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Response = Literal["engaged", "partly_engaged", "not_engaged", "did_not_happen"]
Tag = Literal[
    "new_word", "new_gesture", "looked_at_me", "asked_more", "took_turn", "got_upset", "ran_away",
    "covered_ears", "wanted_phone",
]  # fmt: skip
Context = Literal["tired", "hungry", "unwell", "after_therapy", "tv_on", "visitors"]
SkipReason = Literal[
    "no_time", "child_unwell", "child_not_in_mood", "guests", "forgot", "i_was_tired", "other"
]


class SessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: uuid.UUID
    slot_id: uuid.UUID | None = None
    activity_id: str = Field(max_length=60)
    date: date_
    occurred_at: AwareDatetime
    led_by: uuid.UUID | None = None
    minutes: int | None = Field(default=None, ge=0, le=60)
    response: Response
    ease: Literal[1, 2, 3] | None = None
    success: bool = False
    tags: list[Tag] = Field(default=[], max_length=9)
    context: list[Context] = Field(default=[], max_length=6)
    skip_reason: SkipReason | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def only_one_story(self) -> SessionIn:
        if self.response != "did_not_happen" and self.skip_reason is not None:
            raise ValueError("a skip reason only fits a session that did not happen")
        return self


class SyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SessionIn] = Field(max_length=200)


__all__ = ["SessionIn", "SyncIn", "datetime"]
