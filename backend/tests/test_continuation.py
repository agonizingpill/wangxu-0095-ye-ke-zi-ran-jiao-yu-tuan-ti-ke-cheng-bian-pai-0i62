"""Tests for mid-tour continuation: timing rule, ranking, swaps, idempotency,
shortfall preservation, and concurrent capacity resolution."""

import os
import threading
from datetime import date

import psycopg
from psycopg.rows import dict_row

from domain.continuation import (
    continuation_idle,
    continue_plan,
    register_suspension,
    search_continuation,
    upsert_progress,
)
from domain.seed import seed as seed_catalog
from tests.conftest import create_booked_order, insert_catalog_row, insert_cohort, make_user

DAY = date(2026, 12, 6)
TEST_DAY = date(2026, 12, 7)


# ---------------------------------------------------------------------------
# Pure timing / ranking rules
# ---------------------------------------------------------------------------

def _slot(code, *, venue="pond", starts=600, ends=640, lesson=None, theme="water",
          tags=("water",), age=(8, 12), step=True, open_=True, remaining=24):
    return {
        "code": code, "session_day": DAY, "starts": starts, "ends": ends,
        "capacity": 24, "open": open_, "lesson_code": lesson or f"L-{code}",
        "title": code, "venue": venue, "theme": theme, "interest_tags": list(tags),
        "age_min": age[0], "age_max": age[1], "step_free": step, "remaining": remaining,
        "relevance": 8.0,
    }


def _group(**overrides):
    group = {
        "party_size": 4, "youngest": 8, "oldest": 10,
        "arrival_minute": 0, "departure_minute": 1440,
        "step_free": False, "interest_tags": {"water"},
    }
    group.update(overrides)
    return group


def test_origin_uses_later_of_report_and_dispersal():
    anchor = _slot("A", venue="pond", starts=540, ends=575)
    same_venue_tail = _slot("X", venue="pond", starts=580, ends=610)
    # report (560) earlier than dispersal (575) -> origin 575; same-venue travel 5 -> idle 0
    assert continuation_idle([anchor], [same_venue_tail], anchor, 575) == 0
    # report at 578 is later than dispersal -> origin 578 -> 580-578-5 < 0 -> infeasible
    assert continuation_idle([anchor], [same_venue_tail], anchor, 578) is None
    # cross-venue pond->lab floor travel is 12
    lab_tail = _slot("Y", venue="lab", starts=590, ends=630)
    assert continuation_idle([anchor], [lab_tail], anchor, 575) == 3


def test_kept_original_count_outranks_score():
    group = _group()
    anchor = {**_slot("A", venue="pond", starts=500, ends=530, tags=("water",),
                      age=(8, 12)), "relevance": 8.3, "own_headcount": 4}
    original_b = {**_slot("B", venue="lab", starts=560, ends=590, theme="plants",
                          tags=("plants",), age=(7, 11)),
                  "relevance": 0.6, "own_headcount": 4}
    high_score_new = {**_slot("X", venue="lab", starts=620, ends=660, tags=("water",),
                              age=(8, 10)), "relevance": 8.6}
    current = [anchor, original_b]
    path, summary = search_continuation(
        [anchor, original_b, high_score_new], group, current, [anchor], anchor, 530, set(),
    )
    # Keeping the original B gives kept=2 and beats the higher-scoring all-new list (kept=1).
    assert [s["code"] for s in path] == ["A", "B"]
    assert summary["kept_count"] == 2


def test_equal_kept_count_prefers_original_score():
    group = _group()
    anchor = {**_slot("A", venue="pond", starts=500, ends=530, tags=("water",),
                      age=(8, 12)), "relevance": 8.3, "own_headcount": 4}
    stopped_b = {**_slot("B0", venue="lab", starts=540, ends=570, open_=False),
                 "relevance": 0.0, "own_headcount": 4}
    high = {**_slot("XH", venue="lab", starts=580, ends=620, tags=("water",),
                    age=(8, 10)), "relevance": 8.6}
    low = {**_slot("YL", venue="grove", starts=600, ends=640, theme="plants",
                  tags=("plants",), age=(7, 12)), "relevance": 0.4}
    current = [anchor, stopped_b]
    path, summary = search_continuation(
        [anchor, stopped_b, high, low], group, current, [anchor], anchor, 530, {"B0"},
    )
    # Both tails are new (kept=1); the higher original-formula score wins.
    assert [s["code"] for s in path] == ["A", "XH"]
    assert summary["score"] == 20.57


# ---------------------------------------------------------------------------
# Full service flow against PostgreSQL
# ---------------------------------------------------------------------------

def _seed_hemiao_world(db):
    seed_catalog(db)  # users are not part of seed; add admin separately
    admin_id = make_user(db)
    plan_id = create_booked_order(db, "HEMIAO-6", ["LENS-0900", "SEED-0950"], admin_id)
    register_suspension(db, slot_code="SEED-0950", reported_minute=560,
                        reason="种子拓印教具检修停开", actor=admin_id)
    upsert_progress(db, slot_code="LENS-0900", started_minute=540,
                    dispersed_minute=575, note="进行中")
    db.commit()
    return admin_id, plan_id


def test_happy_swap_seat_accounting_and_retry_idempotency(db):
    from domain.catalog import slots_by_code
    from domain.plans import itinerary_view

    admin_id, plan_id = _seed_hemiao_world(db)

    result = continue_plan(db, plan_id, admin_id, idempotency_key="test-k-1")
    cont = result["continuation"]
    assert cont["status"] == "applied"
    assert cont["kept_codes"] == ["LENS-0900"]
    assert cont["removed_codes"] == ["SEED-0950"]
    assert cont["added_codes"] == ["MESH-0940"]
    assert cont["origin_minute"] == 575
    assert float(cont["score"]) == 21.54
    assert cont["replayed"] is False

    db.commit()  # service writes are visible on the same connection anyway; commit for SQL reads

    current_codes = [r["slot_code"] for r in db.execute(
        "SELECT slot_code FROM wild_plan_slots WHERE plan_id=%s AND status='current' ORDER BY position",
        (plan_id,),
    ).fetchall()]
    assert current_codes == ["LENS-0900", "MESH-0940"]
    removed_row = db.execute(
        "SELECT status, position FROM wild_plan_slots WHERE plan_id=%s AND slot_code='SEED-0950'",
        (plan_id,),
    ).fetchone()
    assert removed_row["status"] == "removed" and removed_row["position"] is None

    reservations = {r["slot_code"]: r for r in db.execute(
        "SELECT slot_code, headcount, released_at FROM wild_reservations WHERE plan_id=%s",
        (plan_id,),
    ).fetchall()}
    assert reservations["LENS-0900"]["headcount"] == 16 and reservations["LENS-0900"]["released_at"] is None
    assert reservations["MESH-0940"]["headcount"] == 16 and reservations["MESH-0940"]["released_at"] is None
    assert reservations["SEED-0950"]["headcount"] == 16 and reservations["SEED-0950"]["released_at"] is not None

    mesh = slots_by_code(db, ["MESH-0940"])[0]
    seed_slot = slots_by_code(db, ["SEED-0950"])[0]
    assert mesh["remaining"] == 8   # 24 - 16
    assert seed_slot["remaining"] == 26  # the swapped-out 16 seats returned

    assert itinerary_view(db, plan_id)["continuations"][0]["status"] == "applied"

    # Same idempotency key retry -> exact replay, no new ledger row / seat move.
    replay = continue_plan(db, plan_id, admin_id, idempotency_key="test-k-1")
    assert replay["continuation"]["replayed"] is True
    assert replay["continuation"]["id"] == cont["id"]
    # Bare retry -> state-based replay as well.
    bare = continue_plan(db, plan_id, admin_id)
    assert bare["continuation"]["replayed"] is True
    count = db.execute(
        "SELECT count(*) AS n FROM wild_plan_continuations WHERE plan_id=%s", (plan_id,),
    ).fetchone()["n"]
    assert count == 1


def test_late_report_shortfall_preserves_original_order_and_seats(db):
    admin_id, plan_id = _seed_hemiao_world(db)
    # Report at 09:38 is later than the 09:35 dispersal; MESH at 09:40 is unreachable
    # from the pond anchor with the 5-minute same-venue floor travel.
    result = continue_plan(db, plan_id, admin_id, report_minute=578)
    cont = result["continuation"]
    assert cont["status"] == "shortfall"
    assert cont["origin_minute"] == 578
    assert cont["removed_codes"] == [] and cont["added_codes"] == [] and cont["kept_codes"] == []

    codes = [r["slot_code"] for r in db.execute(
        "SELECT slot_code FROM wild_plan_slots WHERE plan_id=%s AND status='current' ORDER BY position",
        (plan_id,),
    ).fetchall()]
    assert codes == ["LENS-0900", "SEED-0950"]
    active = db.execute(
        "SELECT slot_code FROM wild_reservations WHERE plan_id=%s AND released_at IS NULL ORDER BY slot_code",
        (plan_id,),
    ).fetchall()
    assert [r["slot_code"] for r in active] == ["LENS-0900", "SEED-0950"]
    assert db.execute(
        "SELECT count(*) AS n FROM wild_plan_continuations WHERE plan_id=%s AND status='shortfall'",
        (plan_id,),
    ).fetchone()["n"] == 1
    # The plan remains confirmed (not released/changed state).
    assert db.execute("SELECT state FROM wild_plans WHERE id=%s", (plan_id,)).fetchone()["state"] == "booked"


def test_original_worker_plan_book_release_regression(db):
    """The stock queue -> worker -> book -> release path still works after the schema change."""
    from core.jobs import enqueue
    from domain.tasks import run as run_task
    from domain.bookings import release

    seed_catalog(db)
    admin_id = make_user(db)
    pid = db.execute(
        "INSERT INTO wild_plans(cohort_code) VALUES ('HEMIAO-6') RETURNING id",
    ).fetchone()["id"]
    enqueue(db, "wild_itinerary", {"plan": pid})
    db.commit()
    job_result = run_task(db, "wild_itinerary", {"plan": pid})
    assert job_result["state"] == "review"
    assert job_result["selected"] == ["LENS-0900", "SEED-0950"]
    db.commit()

    from domain.bookings import book
    book(db, pid, admin_id)
    db.commit()
    assert db.execute("SELECT state FROM wild_plans WHERE id=%s", (pid,)).fetchone()["state"] == "booked"
    assert db.execute(
        "SELECT count(*) AS n FROM wild_reservations WHERE plan_id=%s AND released_at IS NULL",
        (pid,),
    ).fetchone()["n"] == 2

    release(db, pid, admin_id, reason="接驳延期")
    db.commit()
    assert db.execute("SELECT state FROM wild_plans WHERE id=%s", (pid,)).fetchone()["state"] == "released"
    assert db.execute(
        "SELECT count(*) AS n FROM wild_reservations WHERE plan_id=%s AND released_at IS NULL",
        (pid,),
    ).fetchone()["n"] == 0
    from domain.catalog import slots_by_code
    assert slots_by_code(db, ["LENS-0900", "SEED-0950"])[0]["remaining"] == 26


# ---------------------------------------------------------------------------
# Concurrent two-group swap against tight remaining capacity
# ---------------------------------------------------------------------------

def test_concurrent_continuation_serializes_capacity(db):
    """Two groups' only feasible make-up is the same 12-seat slot; 8+8>12."""
    insert_cohort(db, "TCOH-A1", party_size=8, youngest=8, oldest=10,
                  arrival_minute=400, departure_minute=800, step_free=False,
                  interest_tags=["water"], lesson_count=2, session_day=TEST_DAY)
    insert_cohort(db, "TCOH-B1", party_size=8, youngest=15, oldest=17,
                  arrival_minute=400, departure_minute=800, step_free=False,
                  interest_tags=["water"], lesson_count=2, session_day=TEST_DAY)
    insert_catalog_row(db, "A-ANC", "LA-ANC", "A anchor", "grove", "plants",
                       ["plants"], 5, 12, False, TEST_DAY, 500, 540, 24)
    insert_catalog_row(db, "A-TAIL", "LA-TAIL", "A stopped tail", "lab", "water",
                       ["water"], 5, 12, False, TEST_DAY, 580, 620, 24)
    insert_catalog_row(db, "B-ANC", "LB-ANC", "B anchor", "pond", "water",
                       ["water"], 14, 18, False, TEST_DAY, 500, 540, 24)
    insert_catalog_row(db, "B-TAIL", "LB-TAIL", "B stopped tail", "grove", "habitat",
                       ["fieldwork"], 14, 18, False, TEST_DAY, 580, 620, 24)
    insert_catalog_row(db, "CONT-X", "LX-X", "共享补位班", "pond", "water",
                       ["water"], 5, 18, True, TEST_DAY, 600, 640, 12)
    admin_id = make_user(db, username="admin-contest")
    pa = create_booked_order(db, "TCOH-A1", ["A-ANC", "A-TAIL"], admin_id)
    pb = create_booked_order(db, "TCOH-B1", ["B-ANC", "B-TAIL"], admin_id)

    register_suspension(db, slot_code="A-TAIL", reported_minute=520, reason="A 报停", actor=admin_id)
    register_suspension(db, slot_code="B-TAIL", reported_minute=520, reason="B 报停", actor=admin_id)
    upsert_progress(db, slot_code="A-ANC", started_minute=500, dispersed_minute=540, note=None)
    upsert_progress(db, slot_code="B-ANC", started_minute=500, dispersed_minute=540, note=None)
    db.commit()

    outcomes = {}
    errors = {}
    barrier = threading.Barrier(2)

    def run(plan_id, name):
        conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
        try:
            barrier.wait()
            res = continue_plan(conn, plan_id, None)
            conn.commit()
            outcomes[name] = res["continuation"]
        except Exception as exc:  # noqa: BLE001
            errors[name] = repr(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=run, args=(pa, "A")),
               threading.Thread(target=run, args=(pb, "B"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not errors, errors
    statuses = sorted(c["status"] for c in outcomes.values())
    # One wins CONT-X (applied); the other finds no feasible full list and shortfalls.
    assert statuses == ["applied", "shortfall"], outcomes
    applied = next(c for c in outcomes.values() if c["status"] == "applied")
    short = next(c for c in outcomes.values() if c["status"] == "shortfall")
    assert applied["added_codes"] == ["CONT-X"]
    assert applied["removed_codes"] in (["A-TAIL"], ["B-TAIL"])
    assert short["removed_codes"] == [] and short["added_codes"] == []

    # Global capacity invariant: active seats never exceed slot capacity.
    violations = db.execute(
        """SELECT s.code, s.capacity,
                  COALESCE(sum(r.headcount) FILTER (WHERE r.released_at IS NULL), 0) AS occupied
           FROM wild_slots s LEFT JOIN wild_reservations r ON r.slot_code = s.code
           WHERE s.session_day=%s
           GROUP BY s.code, s.capacity
           HAVING COALESCE(sum(r.headcount) FILTER (WHERE r.released_at IS NULL), 0) > s.capacity""",
        (TEST_DAY,),
    ).fetchall()
    assert violations == [], [dict(v) for v in violations]

    x_occupied = db.execute(
        "SELECT COALESCE(sum(headcount),0) AS n FROM wild_reservations "
        "WHERE slot_code='CONT-X' AND released_at IS NULL",
    ).fetchone()["n"]
    assert x_occupied == 8  # exactly one group's 8 seats
