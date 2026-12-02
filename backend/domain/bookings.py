"""Confirm one itinerary per cohort and release its seats transactionally."""

from core.errors import DomainError
from domain.catalog import lock_slots, slots_by_code
from domain.cohorts import by_code
from domain.contracts import PlanState
from domain.itinerary_search import itinerary_cost
from domain.plans import plan_codes, plan_record
from domain.relevance import failure_reasons


def lock_group_and_plan(conn, plan_id):
    initial = plan_record(conn, plan_id)
    cohort = by_code(conn, initial["cohort_code"], lock=True)
    return cohort, plan_record(conn, plan_id, lock=True)


def book(conn, plan_id, actor):
    group, plan = lock_group_and_plan(conn, plan_id)
    if plan["state"] != PlanState.REVIEW:
        raise DomainError(409, "只有完整待审课单可预订")
    if conn.execute(
        "SELECT 1 FROM wild_plans WHERE cohort_code=%s AND state='booked'",
        (group["code"],),
    ).fetchone():
        raise DomainError(409, "团体已有生效课单")

    codes = plan_codes(conn, plan_id)
    lock_slots(conn, codes)
    fresh = slots_by_code(conn, codes)
    if len(fresh) != group["lesson_count"] or [row["code"] for row in fresh] != codes:
        raise DomainError(409, "课单的活动节数或班次顺序已变化")
    if itinerary_cost(tuple(fresh)) is None:
        raise DomainError(409, "课单已不满足活动节数、时序或场地转场条件")
    for slot in fresh:
        if slot["session_day"] != group["session_day"]:
            raise DomainError(409, f'班次 {slot["code"]} 的活动日期已变更')
        reasons = failure_reasons(slot, group)
        if reasons:
            raise DomainError(409, f'班次 {slot["code"]} 不再符合条件：' + ",".join(reasons))

    for code in codes:
        conn.execute(
            "INSERT INTO wild_reservations(plan_id,slot_code,headcount) VALUES (%s,%s,%s)",
            (plan_id, code, group["party_size"]),
        )
    return conn.execute(
        """UPDATE wild_plans SET state='booked', booked_by=%s, booked_at=now() WHERE id=%s
           RETURNING id,cohort_code,state,booked_at""",
        (actor, plan_id),
    ).fetchone()


def release(conn, plan_id, actor, reason):
    _, plan = lock_group_and_plan(conn, plan_id)
    if plan["state"] != PlanState.BOOKED:
        raise DomainError(409, "只有预订后的课单可释放")
    lock_slots(conn, plan_codes(conn, plan_id))
    conn.execute(
        """UPDATE wild_reservations SET released_at=now()
           WHERE plan_id=%s AND released_at IS NULL""",
        (plan_id,),
    )
    return conn.execute(
        """UPDATE wild_plans SET state='released', released_by=%s,released_at=now(),release_reason=%s
           WHERE id=%s RETURNING id,cohort_code,state,released_at,release_reason""",
        (actor, reason, plan_id),
    ).fetchone()
