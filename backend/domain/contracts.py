"""Validate program intake and share request vocabulary across modules."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Interest(StrEnum):
    WATER = "water"
    PLANTS = "plants"
    ANIMALS = "animals"
    FIELDWORK = "fieldwork"


class PlanState(StrEnum):
    QUEUED = "queued"
    REVIEW = "review"
    SHORTFALL = "shortfall"
    BOOKED = "booked"
    RELEASED = "released"


class GroupRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,23}$")
    school: str = Field(min_length=2, max_length=80)
    session_day: date
    party_size: int = Field(ge=3, le=48)
    youngest: int = Field(ge=5, le=18)
    oldest: int = Field(ge=5, le=18)
    arrival_minute: int = Field(ge=0, le=1425)
    departure_minute: int = Field(ge=45, le=1440)
    step_free: bool
    interest_tags: set[Interest] = Field(min_length=1, max_length=4)
    lesson_count: int = Field(ge=2, le=3)

    @model_validator(mode="after")
    def check_group_bounds(self):
        if self.youngest > self.oldest:
            raise ValueError("最小年龄不能高于最大年龄")
        if self.departure_minute - self.arrival_minute < 45:
            raise ValueError("入场与离场之间至少保留 45 分钟")
        return self


class ReleaseNote(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=2, max_length=160)
