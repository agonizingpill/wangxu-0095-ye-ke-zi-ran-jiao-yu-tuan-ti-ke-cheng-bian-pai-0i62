"""HTTP surface for mid-tour suspension reports and itinerary continuation."""

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from core.access import allow
from core.db import transaction
from domain.continuation import (
    continue_plan,
    list_continuations,
    list_progress,
    list_suspensions,
    register_suspension,
    upsert_progress,
)

router = APIRouter(tags=["Field continuation"])


class SuspensionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    slot_code: str = Field(min_length=1, max_length=40)
    reported_minute: int = Field(ge=0, le=1439)
    reason: str = Field(min_length=2, max_length=160)


class ProgressRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    slot_code: str = Field(min_length=1, max_length=40)
    started_minute: int = Field(ge=0, le=1439)
    dispersed_minute: int | None = Field(default=None, ge=0, le=1440)
    note: str | None = Field(default=None, max_length=160)


class ContinueRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    idempotency_key: str | None = Field(default=None, min_length=1, max_length=120)
    report_minute: int | None = Field(default=None, ge=0, le=1439)
    note: str | None = Field(default=None, max_length=160)


@router.post("/slot-suspensions", status_code=201)
def create_suspension(data: SuspensionRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return register_suspension(
            conn, slot_code=data.slot_code, reported_minute=data.reported_minute,
            reason=data.reason, actor=user["id"],
        )


@router.get("/slot-suspensions")
def get_suspensions(day: date | None = None, _user=Depends(allow())):
    with transaction() as conn:
        return {"suspensions": list_suspensions(conn, day)}


@router.post("/slot-progress", status_code=201)
def create_progress(data: ProgressRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return upsert_progress(
            conn, slot_code=data.slot_code, started_minute=data.started_minute,
            dispersed_minute=data.dispersed_minute, note=data.note,
        )


@router.get("/slot-progress")
def get_progress(day: date | None = None, _user=Depends(allow())):
    with transaction() as conn:
        return {"progress": list_progress(conn, day)}


@router.post("/plans/{plan_id}/continue")
def continue_booked_plan(
    plan_id: int,
    data: ContinueRequest | None = None,
    user=Depends(allow("operator", "admin")),
):
    body = data or ContinueRequest()
    with transaction() as conn:
        return continue_plan(
            conn, plan_id, user["id"],
            idempotency_key=body.idempotency_key,
            report_minute=body.report_minute,
            note=body.note,
        )


@router.get("/plans/{plan_id}/continuations")
def get_continuations(plan_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return {"plan_id": plan_id, "continuations": list_continuations(conn, plan_id)}
