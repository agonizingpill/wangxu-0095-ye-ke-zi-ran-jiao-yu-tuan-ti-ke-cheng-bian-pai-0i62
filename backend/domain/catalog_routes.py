"""Read-only program catalog and a day-specific capacity view."""

from datetime import date

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.catalog import lessons, slots_for_day

router = APIRouter(tags=["School programs"])


@router.get("/lessons")
def available_lessons(_user=Depends(allow())):
    with transaction() as conn:
        return {"lessons": lessons(conn)}


@router.get("/slots")
def slots(day: date, _user=Depends(allow())):
    with transaction() as conn:
        return {"day": day, "slots": slots_for_day(conn, day)}
