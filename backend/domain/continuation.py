"""Mid-tour continuation for a confirmed (booked) itinerary.

The group is already underway: every slot with a progress record is kept as-is
and keeps its occupied seats.  The transition out of the last started venue is
timed from ``max(报停时刻, 散场时刻)`` plus the fixed floor travel minutes.

Feasible full lists (same lesson count as the original order) are ranked by

    1. number of original plan slots preserved (descending),
    2. the original whole-itinerary arrangement score (descending),
    3. earlier start sequence, then lexicographically smaller codes.

If no full-length continuation exists the original plan and seats are untouched
and a ``shortfall`` ledger row is written.  A successful swap releases only the
reservations of swapped-out slots; retries replay the existing ledger row and
never swap seats twice.
"""

from collections import Counter
from itertools import combinations

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.catalog import slots_for_day
from domain.cohorts import by_code
from domain.contracts import PlanState
from domain.itinerary_search import transition_minutes
from domain.plans import plan_record
from domain.relevance import relevance

_MAX_TAIL_CANDIDATES = 100

_CURRENT_PLAN_SLOTS = """
    SELECT ps.position, ps.origin AS plan_origin, ps.relevance AS stored_relevance,
           ps.continuation_id,
           s.code, s.session_day, s.starts, s.ends, s.capacity, s.open, s.lesson_code,
           l.title, l.venue, l.theme, l.interest_tags, l.age_min, l.age_max, l.step_free,
           s.capacity - COALESCE((
               SELECT sum(headcount) FROM wild_reservations r
               WHERE r.slot_code = s.code AND r.released_at IS NULL
           ), 0) AS remaining,
           (SELECT r.headcount FROM wild_reservations r
            WHERE r.plan_id = ps.plan_id AND r.slot_code = s.code) AS own_headcount
    FROM wild_plan_slots ps
    JOIN wild_slots s ON s.code = ps.slot_code
    JOIN wild_lessons l ON l.code = s.lesson_code
    WHERE ps.plan_id = %s AND ps.status = 'current'
    ORDER BY ps.position
"""


def continuation_idle(started: list[dict], tail: list[dict], anchor: dict,
                      origin_minute: int) -> int | None:
    """Sum residual idle minutes; ``None`` when distinct-lesson/timing fails."""
    path = list(started) + list(tail)
    if len({slot["lesson_code"] for slot in path}) != len(path):
        return None

    idle = 0
    # Edges inside the already-started prefix follow the scheduled ends.
    for left, right in zip(started, started[1:]):
        remaining = right["starts"] - left["ends"] - transition_minutes(left, right)
        if remaining < 0:
            return None
        idle += remaining

    # The edge leaving the last started venue starts at max(report, dispersal).
    if tail:
        first = tail[0]
        remaining = first["starts"] - origin_minute - transition_minutes(anchor, first)
        if remaining < 0:
            return None
        idle += remaining
        for left, right in zip(tail, tail[1:]):
            remaining = right["starts"] - left["ends"] - transition_minutes(left, right)
            if remaining < 0:
                return None
            idle += remaining
    return idle


def arrangement_score(path: list[dict], idle: int) -> tuple[float, list[str]]:
    themes = sorted({slot["theme"] for slot in path})
    score = round(
        sum(slot["relevance"] for slot in path)
        + 5 * len(themes)
        - 0.035 * idle,
        3,
    )
    return score, themes


def search_continuation(day_slots: list[dict], group: dict, current_rows: list[dict],
                        started_rows: list[dict], anchor: dict, origin_minute: int,
                        stopped_codes: set[str]) -> tuple[list[dict], dict]:
    """Return the optimal full-length continuation path and its ranking summary."""
    total = len(current_rows)
    started_codes = {row["code"] for row in started_rows}
    current_codes = {row["code"] for row in current_rows}
    own_headcount = {row["code"]: row["own_headcount"] or 0 for row in current_rows}
    party = group["party_size"]

    pool: list[dict] = []
    rejected: Counter[str] = Counter()
    for slot in day_slots:
        code = slot["code"]
        if code in started_codes:
            continue
        failures: list[str] = []
        if not slot["open"] or code in stopped_codes:
            failures.append("closed")
        if slot["starts"] < group["arrival_minute"] or slot["ends"] > group["departure_minute"]:
            failures.append("outside_visit")
        if slot["age_min"] > group["youngest"] or slot["age_max"] < group["oldest"]:
            failures.append("age_band")
        if group["step_free"] and not slot["step_free"]:
            failures.append("step_access")
        # Slots already on this plan keep their own occupied seats, so the
        # capacity check adds this plan's reservation back to the remainder.
        available = slot["remaining"] + (own_headcount.get(code, 0) if code in current_codes else 0)
        if party > available:
            failures.append("capacity")
        if failures:
            rejected.update(failures)
            continue
        pool.append({**slot, "relevance": relevance(slot, group)})

    pool.sort(key=lambda item: (item["starts"], item["code"]))
    summary: dict = {
        "origin_minute": origin_minute,
        "anchor_code": anchor["code"],
        "eligible_tail_count": len(pool),
        "filter_counts": dict(rejected),
        "themes": [],
        "score": None,
    }

    tail_count = total - len(started_rows)
    if tail_count < 0 or tail_count > len(pool):
        return [], summary
    if len(pool) > _MAX_TAIL_CANDIDATES:
        return [], {**summary, "search_limit": _MAX_TAIL_CANDIDATES,
                    "instruction": "请先缩小访问时段"}

    best_path: list[dict] | None = None
    best_key = None
    for combo in combinations(pool, tail_count):
        tail = list(combo)  # pool is already ordered by (starts, code)
        idle = continuation_idle(started_rows, tail, anchor, origin_minute)
        if idle is None:
            continue
        path = list(started_rows) + tail
        score, themes = arrangement_score(path, idle)
        kept_count = len(started_codes) + sum(1 for slot in tail if slot["code"] in current_codes)
        order = (
            -kept_count,
            -score,
            tuple(slot["starts"] for slot in path),
            tuple(slot["code"] for slot in path),
        )
        if best_key is None or order < best_key:
            best_key, best_path = order, path
            summary.update(score=score, themes=themes, idle_after_travel=idle,
                           kept_count=kept_count)

    if best_path is None:
        return [], summary
    return best_path, summary


# ---------------------------------------------------------------------------
# Disruption intake (报停 / 开课进度)
# ---------------------------------------------------------------------------

def register_suspension(conn, *, slot_code: str, reported_minute: int,
                         reason: str, actor: int | None) -> dict:
    slot = conn.execute(
        "SELECT code, session_day FROM wild_slots WHERE code=%s", (slot_code,),
    ).fetchone()
    if slot is None:
        raise DomainError(404, f"班次 {slot_code} 不存在")
    try:
        row = conn.execute(
            """INSERT INTO wild_slot_suspensions(slot_code, session_day, reported_minute,
                                                  reason, reported_by)
               VALUES (%s, %s, %s, %s, %s)
               RETURNING id, slot_code, session_day, reported_minute, reason, reported_by, created_at""",
            (slot_code, slot["session_day"], reported_minute, reason, actor),
        ).fetchone()
    except Exception as exc:  # unique violation on slot_code
        if exc.__class__.__name__ == "UniqueViolation":
            raise DomainError(409, f"班次 {slot_code} 已登记报停") from None
        raise
    # 报停即停开：编排与预订复核都会把该班次视为 closed。
    conn.execute("UPDATE wild_slots SET open=false WHERE code=%s", (slot_code,))
    return row


def upsert_progress(conn, *, slot_code: str, started_minute: int,
                     dispersed_minute: int | None, note: str | None) -> dict:
    slot = conn.execute(
        "SELECT code, ends FROM wild_slots WHERE code=%s", (slot_code,),
    ).fetchone()
    if slot is None:
        raise DomainError(404, f"班次 {slot_code} 不存在")
    if dispersed_minute is None:
        dispersed_minute = slot["ends"]
    if dispersed_minute < started_minute:
        raise DomainError(422, "散场时刻不能早于开课时刻")
    return conn.execute(
        """INSERT INTO wild_slot_progress(slot_code, started_minute, dispersed_minute, note)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (slot_code) DO UPDATE
             SET started_minute=EXCLUDED.started_minute,
                 dispersed_minute=EXCLUDED.dispersed_minute,
                 note=EXCLUDED.note, updated_at=now()
           RETURNING slot_code, started_minute, dispersed_minute, note, updated_at""",
        (slot_code, started_minute, dispersed_minute, note),
    ).fetchone()


def list_suspensions(conn, day=None) -> list[dict]:
    if day is None:
        return conn.execute(
            """SELECT s.*, l.title FROM wild_slot_suspensions s
               JOIN wild_slots sl ON sl.code=s.slot_code
               JOIN wild_lessons l ON l.code=sl.lesson_code
               ORDER BY s.reported_minute, s.id""",
        ).fetchall()
    return conn.execute(
        """SELECT s.*, l.title FROM wild_slot_suspensions s
           JOIN wild_slots sl ON sl.code=s.slot_code
           JOIN wild_lessons l ON l.code=sl.lesson_code
           WHERE s.session_day=%s ORDER BY s.reported_minute, s.id""",
        (day,),
    ).fetchall()


def list_progress(conn, day=None) -> list[dict]:
    if day is None:
        return conn.execute(
            """SELECT p.* FROM wild_slot_progress p
               JOIN wild_slots s ON s.code=p.slot_code ORDER BY p.started_minute""",
        ).fetchall()
    return conn.execute(
        """SELECT p.* FROM wild_slot_progress p
           JOIN wild_slots s ON s.code=p.slot_code
           WHERE s.session_day=%s ORDER BY p.started_minute""",
        (day,),
    ).fetchall()


def list_continuations(conn, plan_id: int) -> list[dict]:
    return conn.execute(
        "SELECT * FROM wild_plan_continuations WHERE plan_id=%s ORDER BY id",
        (plan_id,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Continuation apply
# ---------------------------------------------------------------------------

def _insert_continuation(conn, *, plan_id, status, anchor, report_minute,
                         dispersal_minute, origin_minute, kept_codes, removed_codes,
                         added_codes, result_codes, kept_count, original_count,
                         score, summary, actor, idempotency_key) -> int:
    row = conn.execute(
        """INSERT INTO wild_plan_continuations(
               plan_id, idempotency_key, status, anchor_slot_code, report_minute,
               dispersal_minute, origin_minute, kept_codes, removed_codes, added_codes,
               result_codes, kept_count, original_count, score, summary, requested_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (plan_id, idempotency_key, status, anchor, report_minute, dispersal_minute,
         origin_minute, kept_codes, removed_codes, added_codes, result_codes,
         kept_count, original_count, score, Jsonb(summary), actor),
    ).fetchone()
    return row["id"]


def _public_continuation(row: dict, *, replayed: bool, message: str | None = None) -> dict:
    payload = dict(row)
    payload["replayed"] = replayed
    if message:
        payload["message"] = message
    return payload


def _result(conn, row: dict, *, replayed: bool, message: str | None = None) -> dict:
    from domain.plans import itinerary_view

    view = itinerary_view(conn, row["plan_id"])
    return {
        "continuation": _public_continuation(row, replayed=replayed, message=message),
        "plan": view["plan"],
        "itinerary": view["itinerary"],
        "continuations": view["continuations"],
    }


def continue_plan(conn, plan_id: int, actor: int | None, *,
                  idempotency_key: str | None = None,
                  report_minute: int | None = None,
                  note: str | None = None) -> dict:
    # Client-supplied idempotency key: replay the exact prior decision.
    if idempotency_key:
        prior = conn.execute(
            "SELECT * FROM wild_plan_continuations WHERE idempotency_key=%s",
            (idempotency_key,),
        ).fetchone()
        if prior is not None:
            if prior["plan_id"] != plan_id:
                raise DomainError(409, "幂等键已用于其他课单的续排")
            return _result(conn, prior, replayed=True)

    # Lock in the same cohort->plan order as bookings to avoid lock cycles.
    plan = plan_record(conn, plan_id)
    if plan["state"] != PlanState.BOOKED:
        raise DomainError(409, "只有已确认（booked）课单可以续排")
    cohort = by_code(conn, plan["cohort_code"], lock=True)
    plan = plan_record(conn, plan_id, lock=True)

    latest = conn.execute(
        "SELECT * FROM wild_plan_continuations WHERE plan_id=%s ORDER BY id DESC LIMIT 1",
        (plan_id,),
    ).fetchone()
    # Bare retry after a completed swap: the disruption is already resolved
    # (no suspension attached to a current slot) -> replay without touching seats.
    if latest is not None and latest["status"] == "applied" and not idempotency_key:
        pending = conn.execute(
            """SELECT 1 FROM wild_slot_suspensions s
               JOIN wild_plan_slots ps ON ps.slot_code = s.slot_code
               WHERE ps.plan_id = %s AND ps.status = 'current' LIMIT 1""",
            (plan_id,),
        ).fetchone()
        if pending is None:
            return _result(conn, latest, replayed=True)

    current = conn.execute(_CURRENT_PLAN_SLOTS, (plan_id,)).fetchall()
    if not current:
        raise DomainError(409, "课单没有当前班次，无法续排")
    pre_codes = [row["code"] for row in current]
    pre_set = set(pre_codes)
    original_count = len(current)

    progress = {
        row["slot_code"]: row
        for row in conn.execute(
            "SELECT * FROM wild_slot_progress WHERE slot_code = ANY(%s)", (pre_codes,),
        ).fetchall()
    }
    started = [row for row in current if row["code"] in progress]
    if not started:
        raise DomainError(409, "未登记任何已开课班次，无法确定续排起点")
    started.sort(key=lambda row: (row["starts"], row["code"]))
    anchor = started[-1]
    anchor_progress = progress[anchor["code"]]
    dispersal_minute = (
        anchor_progress["dispersed_minute"]
        if anchor_progress["dispersed_minute"] is not None
        else anchor["ends"]
    )
    started_codes = {row["code"] for row in started}

    # Serialize all capacity-mutating decisions for the day on slot row locks;
    # every other seat-mutating path takes the same ordered slot locks.
    conn.execute(
        "SELECT code FROM wild_slots WHERE session_day=%s ORDER BY code FOR UPDATE",
        (cohort["session_day"],),
    ).fetchall()
    day_slots = slots_for_day(conn, cohort["session_day"])

    suspensions = {
        row["slot_code"]: row
        for row in conn.execute(
            "SELECT * FROM wild_slot_suspensions WHERE session_day=%s",
            (cohort["session_day"],),
        ).fetchall()
    }
    stopped_codes = {
        code for code in pre_codes
        if code in suspensions and code not in started_codes
    }

    if report_minute is None:
        reports = [suspensions[code]["reported_minute"] for code in stopped_codes]
        if reports:
            report_minute = max(reports)
    if report_minute is None:
        raise DomainError(400, "缺少报停时刻：请先登记报停，或在请求中提供 report_minute")

    origin_minute = max(report_minute, dispersal_minute)
    # Started rows feed the scorer with the same relevance formula.
    started_for_search = [{**row, "relevance": relevance(row, cohort)} for row in started]

    path, summary = search_continuation(
        day_slots, cohort, current, started_for_search, anchor, origin_minute, stopped_codes,
    )
    summary["note"] = note

    # 排不齐原定节数：原单原座，只留一条 shortfall 台账。
    if len(path) != original_count:
        cid = _insert_continuation(
            conn, plan_id=plan_id, status="shortfall", anchor=anchor["code"],
            report_minute=report_minute, dispersal_minute=dispersal_minute,
            origin_minute=origin_minute, kept_codes=[], removed_codes=[], added_codes=[],
            result_codes=pre_codes, kept_count=0, original_count=original_count,
            score=None, summary={**summary, "reason": "shortfall"}, actor=actor,
            idempotency_key=idempotency_key,
        )
        row = conn.execute(
            "SELECT * FROM wild_plan_continuations WHERE id=%s", (cid,),
        ).fetchone()
        return _result(conn, row, replayed=False,
                       message="排不齐原定节数，已保留原单原座")

    path_codes = [slot["code"] for slot in path]
    path_set = set(path_codes)
    kept_codes = [code for code in pre_codes if code in path_set]
    removed_codes = [code for code in pre_codes if code not in path_set]
    added_codes = [code for code in path_codes if code not in pre_set]
    score = summary["score"]

    cid = _insert_continuation(
        conn, plan_id=plan_id, status="applied", anchor=anchor["code"],
        report_minute=report_minute, dispersal_minute=dispersal_minute,
        origin_minute=origin_minute, kept_codes=kept_codes, removed_codes=removed_codes,
        added_codes=added_codes, result_codes=path_codes, kept_count=len(kept_codes),
        original_count=original_count, score=score, summary=summary, actor=actor,
        idempotency_key=idempotency_key,
    )

    # 1) 换下的班次：课单位次留痕为 removed，并只释放本单在该班的未退座位。
    for code in removed_codes:
        conn.execute(
            """UPDATE wild_plan_slots
               SET status='removed', position=NULL, removed_at=now(), continuation_id=%s
               WHERE plan_id=%s AND slot_code=%s""",
            (cid, plan_id, code),
        )
        conn.execute(
            """UPDATE wild_reservations SET released_at=now()
               WHERE plan_id=%s AND slot_code=%s AND released_at IS NULL""",
            (plan_id, code),
        )

    # 2) 按新编排顺序重排当前课单；补上的班次写入位次并占用余位。
    for position, slot in enumerate(path, start=1):
        code = slot["code"]
        if code in pre_set:
            conn.execute(
                """UPDATE wild_plan_slots
                   SET status='current', position=%s, relevance=%s, origin='original',
                       removed_at=NULL, continuation_id=%s
                   WHERE plan_id=%s AND slot_code=%s""",
                (position, slot["relevance"], cid, plan_id, code),
            )
        else:
            conn.execute(
                """INSERT INTO wild_plan_slots(
                       plan_id, slot_code, position, relevance, status, origin, continuation_id)
                   VALUES (%s, %s, %s, %s, 'current', 'added', %s)
                   ON CONFLICT (plan_id, slot_code) DO UPDATE
                       SET status='current', position=EXCLUDED.position,
                           relevance=EXCLUDED.relevance, origin='added',
                           removed_at=NULL, continuation_id=EXCLUDED.continuation_id""",
                (plan_id, code, position, slot["relevance"], cid),
            )
            conn.execute(
                """INSERT INTO wild_reservations(plan_id, slot_code, headcount)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (plan_id, slot_code) DO UPDATE
                       SET released_at=NULL, headcount=EXCLUDED.headcount""",
                (plan_id, code, cohort["party_size"]),
            )

    row = conn.execute(
        "SELECT * FROM wild_plan_continuations WHERE id=%s", (cid,),
    ).fetchone()
    return _result(conn, row, replayed=False)
