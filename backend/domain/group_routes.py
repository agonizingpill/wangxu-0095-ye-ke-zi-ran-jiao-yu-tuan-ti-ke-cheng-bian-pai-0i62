"""Register education cohorts and inspect their planning requirements."""

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.cohorts import by_code, register
from domain.contracts import GroupRequest

router = APIRouter(prefix="/cohorts", tags=["Visiting cohorts"])


@router.get("")
def list_groups(_user=Depends(allow())):
    with transaction() as conn:
        rows = conn.execute(
            """SELECT code,school,session_day,party_size,step_free,lesson_count
               FROM wild_cohorts ORDER BY session_day,code LIMIT 100"""
        ).fetchall()
    return {"cohorts": rows}


@router.get("/{code}")
def group_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        row = by_code(conn, code)
        plans = conn.execute(
            "SELECT id,state FROM wild_plans WHERE cohort_code=%s ORDER BY id DESC LIMIT 20",
            (code,),
        ).fetchall()
    return {"cohort": row, "plans": plans}


@router.post("", status_code=201)
def register_group(data: GroupRequest, user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return register(conn, data, user["id"])
