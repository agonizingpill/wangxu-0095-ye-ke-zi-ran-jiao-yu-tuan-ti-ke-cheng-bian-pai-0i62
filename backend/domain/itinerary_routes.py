"""Worker-backed proposals and administrative booking decisions."""

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.bookings import book, release
from domain.contracts import PlanState, ReleaseNote
from domain.plans import itinerary_view, queue_plan

router = APIRouter(tags=["Field itineraries"])


@router.post("/cohorts/{code}/plans", status_code=202)
def build_plan(code: str, _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return queue_plan(conn, code)


@router.get("/plans")
def list_plans(state: PlanState | None = None, _user=Depends(allow())):
    with transaction() as conn:
        state_arg = state.value if state else None
        rows = conn.execute(
            """SELECT id,cohort_code,state,booked_at,released_at FROM wild_plans
               WHERE (%s::text IS NULL OR state=%s) ORDER BY id DESC LIMIT 100""",
            (state_arg, state_arg),
        ).fetchall()
    return {"plans": rows}


@router.get("/plans/{plan_id}")
def plan_detail(plan_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return itinerary_view(conn, plan_id)


@router.post("/plans/{plan_id}/book")
def book_plan(plan_id: int, user=Depends(allow("admin"))):
    with transaction() as conn:
        return book(conn, plan_id, user["id"])


@router.post("/plans/{plan_id}/release")
def release_plan(plan_id: int, data: ReleaseNote, user=Depends(allow("admin"))):
    with transaction() as conn:
        return release(conn, plan_id, user["id"], data.reason)
