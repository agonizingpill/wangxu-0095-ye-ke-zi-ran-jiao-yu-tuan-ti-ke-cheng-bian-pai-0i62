"""Assemble plans asynchronously from a current capacity snapshot."""

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.catalog import slots_for_day
from domain.cohorts import by_code
from domain.contracts import PlanState
from domain.itinerary_search import plan_slots
from domain.plans import plan_record


def run(conn, kind, payload):
    if kind != "wild_itinerary":
        raise DomainError(422, "未知的课程编排任务")
    plan_id = payload["plan"]
    plan = plan_record(conn, plan_id, lock=True)
    if plan["state"] != PlanState.QUEUED:
        raise DomainError(409, "课单已计算")
    group = by_code(conn, plan["cohort_code"])
    slots = slots_for_day(conn, group["session_day"])
    path, summary = plan_slots(slots, group)
    state = PlanState.REVIEW if len(path) == group["lesson_count"] else PlanState.SHORTFALL
    for position, slot in enumerate(path, start=1):
        conn.execute(
            """INSERT INTO wild_plan_slots(plan_id,slot_code,position,relevance)
               VALUES (%s,%s,%s,%s)""",
            (plan_id, slot["code"], position, slot["relevance"]),
        )
    conn.execute(
        "UPDATE wild_plans SET state=%s,ranking=%s WHERE id=%s",
        (state.value, Jsonb(summary), plan_id),
    )
    return {"plan_id": plan_id, "state": state.value, "selected": [slot["code"] for slot in path]}
