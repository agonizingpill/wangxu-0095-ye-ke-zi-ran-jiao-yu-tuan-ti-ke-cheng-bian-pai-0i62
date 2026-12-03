"""Queue planning work and expose itinerary proceedings with slot details."""

from core.errors import DomainError
from core.jobs import enqueue
from domain.cohorts import by_code


def queue_plan(conn, code):
    by_code(conn, code, lock=True)
    if conn.execute(
        "SELECT 1 FROM wild_plans WHERE cohort_code=%s AND state='booked'",
        (code,),
    ).fetchone():
        raise DomainError(409, "团体已有预订，请先释放原课单")
    plan = conn.execute(
        "INSERT INTO wild_plans(cohort_code) VALUES (%s) RETURNING id,state", (code,),
    ).fetchone()
    return {**plan, "job": enqueue(conn, "wild_itinerary", {"plan": plan["id"]})}


def plan_record(conn, plan_id, *, lock=False):
    query = "SELECT * FROM wild_plans WHERE id=%s"
    plan = conn.execute(query + (" FOR UPDATE" if lock else ""), (plan_id,)).fetchone()
    if plan is None:
        raise DomainError(404, "未找到课单")
    return plan


def plan_codes(conn, plan_id):
    return [
        row["slot_code"] for row in conn.execute(
            "SELECT slot_code FROM wild_plan_slots WHERE plan_id=%s AND status='current' ORDER BY position",
            (plan_id,),
        )
    ]


def itinerary_view(conn, plan_id):
    plan = plan_record(conn, plan_id, lock=True)
    assigned = conn.execute(
        """SELECT ps.position,ps.relevance,ps.origin,ps.continuation_id,s.code,l.title,l.venue,l.theme,
                  s.starts,s.ends,s.open,
                  r.headcount AS reserved,r.released_at
           FROM wild_plan_slots ps
           JOIN wild_slots s ON s.code=ps.slot_code
           JOIN wild_lessons l ON l.code=s.lesson_code
           LEFT JOIN wild_reservations r ON r.plan_id=ps.plan_id AND r.slot_code=ps.slot_code
           WHERE ps.plan_id=%s AND ps.status='current' ORDER BY ps.position""",
        (plan_id,),
    ).fetchall()
    continuations = conn.execute(
        "SELECT * FROM wild_plan_continuations WHERE plan_id=%s ORDER BY id",
        (plan_id,),
    ).fetchall()
    return {"plan": plan, "itinerary": assigned, "continuations": continuations}
