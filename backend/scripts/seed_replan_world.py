"""Build the "研学团上到一半、后续班次报停" scenario world.

The fixture is the synthetic environment for the continuation workflow:

* HEMIAO-6 禾苗小学 (16 人) has a confirmed order [LENS-0900, SEED-0950];
  LENS-0900 (pond) is already running/dispersed, SEED-0950 is reported stopped.
* NINGPU-08 宁浦自然小组 (8 人) has [RIDGE-0800, BARK-1015]; RIDGE-0800 is
  finished, BARK-1015 is reported stopped.  Its only feasible make-up is the
  same MESH-0940 that HEMIAO prefers, so the two continue calls compete for
  MESH's 24 seats (16 + 8 == 24).
* WETLAND-3 湿地研学三团 (12 人) has [MARSH-0900, MOSS-1030]; the stop report
  (10:00) arrives after the anchor dispersal (09:40), making every full-length
  continuation infeasible -> the original order and seats must be preserved.

All confirmed orders are written through the real ``book`` domain path, so the
fixture exercises the same capacity/validation/seat logic as the API.

Usage:
    python -m scripts.seed_replan_world --reset
    python -m scripts.seed_replan_world          # idempotent ensure
"""

import argparse
import json
from datetime import date

from psycopg.types.json import Jsonb

from core.bootstrap import migrate
from core.db import transaction
from domain.bookings import book
from domain.continuation import register_suspension, upsert_progress
from domain.relevance import relevance
from scripts.seed_demo import demo

DAY = date(2026, 12, 6)

EXTRA_LESSONS = (
    ("MARSH-WALK", "湿地步道观察", "ridge", "habitat", ["fieldwork", "plants"], 9, 14, False),
    ("MOSS-SAMPLE", "山脊苔藓样方", "ridge", "habitat", ["fieldwork", "plants"], 9, 14, False),
)

EXTRA_SLOTS = (
    ("MARSH-0900", "MARSH-WALK", 540, 580, 20, True),
    ("MOSS-1030", "MOSS-SAMPLE", 630, 670, 20, True),
)

EXTRA_COHORTS = (
    {
        "code": "NINGPU-08", "school": "宁浦自然小组", "session_day": DAY,
        "party_size": 8, "youngest": 8, "oldest": 11,
        "arrival_minute": 450, "departure_minute": 720, "step_free": False,
        "interest_tags": ["plants", "animals"], "lesson_count": 2,
    },
    {
        "code": "WETLAND-3", "school": "湿地研学三团", "session_day": DAY,
        "party_size": 12, "youngest": 10, "oldest": 13,
        "arrival_minute": 500, "departure_minute": 720, "step_free": False,
        "interest_tags": ["fieldwork", "plants"], "lesson_count": 2,
    },
)

# Confirmed original orders (the state before the disruption).
ORDERS = {
    "HEMIAO-6": ["LENS-0900", "SEED-0950"],
    "NINGPU-08": ["RIDGE-0800", "BARK-1015"],
    "WETLAND-3": ["MARSH-0900", "MOSS-1030"],
}

# Already-started / finished sessions that must be kept (slot -> start, dispersal, note).
PROGRESS = {
    "LENS-0900": (540, 575, "池岸放大观察进行中，09:35 散场"),
    "RIDGE-0800": (480, 520, "山脊地衣样方已完成，08:40 散场"),
    "MARSH-0900": (540, 580, "湿地步道观察进行中，09:40 散场"),
}

# 报停记录：slot -> (reported_minute, reason)
SUSPENSIONS = {
    "SEED-0950": (560, "种子指纹拓印教具检修，后续班次临时停开"),
    "BARK-1015": (560, "树皮触迹场地湿滑封闭，临时停开"),
    "MOSS-1030": (600, "山脊样方天气突变，后续班次临时停开"),
}


def reset_schema():
    with transaction() as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO wangxu")


def ensure_catalog_and_cohorts(conn):
    for row in EXTRA_LESSONS:
        conn.execute(
            """INSERT INTO wild_lessons(code,title,venue,theme,interest_tags,age_min,age_max,step_free)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            row,
        )
    for code, lesson, starts, ends, capacity, active in EXTRA_SLOTS:
        conn.execute(
            """INSERT INTO wild_slots(code,lesson_code,session_day,starts,ends,capacity,open)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (code, lesson, DAY, starts, ends, capacity, active),
        )
    for cohort in EXTRA_COHORTS:
        conn.execute(
            """INSERT INTO wild_cohorts(code,school,session_day,party_size,youngest,oldest,
                       arrival_minute,departure_minute,step_free,interest_tags,lesson_count)
               VALUES (%(code)s,%(school)s,%(session_day)s,%(party_size)s,%(youngest)s,%(oldest)s,
                       %(arrival_minute)s,%(departure_minute)s,%(step_free)s,%(interest_tags)s,
                       %(lesson_count)s)
               ON CONFLICT DO NOTHING""",
            cohort,
        )


def ensure_booked_order(conn, code: str, codes: list[str], admin_id: int) -> int:
    existing = conn.execute(
        "SELECT id FROM wild_plans WHERE cohort_code=%s AND state='booked'", (code,),
    ).fetchone()
    if existing is not None:
        return existing["id"]

    group = conn.execute("SELECT * FROM wild_cohorts WHERE code=%s", (code,)).fetchone()
    plan_id = conn.execute(
        "INSERT INTO wild_plans(cohort_code,state,ranking) VALUES (%s,'review',%s) RETURNING id",
        (code, Jsonb({"source": "seed_replan_world", "order": codes})),
    ).fetchone()["id"]

    rows = conn.execute(
        """SELECT s.code,s.starts,s.ends,s.capacity,s.open,s.lesson_code,l.title,l.venue,
                  l.theme,l.interest_tags,l.age_min,l.age_max,l.step_free
           FROM wild_slots s JOIN wild_lessons l ON l.code=s.lesson_code
           WHERE s.code = ANY(%s)""",
        (codes,),
    ).fetchall()
    by_code = {row["code"]: row for row in rows}
    for position, slot_code in enumerate(codes, start=1):
        slot = by_code[slot_code]
        conn.execute(
            """INSERT INTO wild_plan_slots(plan_id,slot_code,position,relevance)
               VALUES (%s,%s,%s,%s)""",
            (plan_id, slot_code, position, relevance(slot, group)),
        )
    book(conn, plan_id, admin_id)
    return plan_id


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="drop and rebuild the schema first")
    args = parser.parse_args()

    if args.reset:
        reset_schema()
    migrate()
    demo()  # users + base catalog + HEMIAO cohort (idempotent)

    summary = {"plans": {}, "progress": [], "suspensions": []}
    with transaction() as conn:
        admin_id = conn.execute(
            "SELECT id FROM users WHERE username='admin'",
        ).fetchone()["id"]
        ensure_catalog_and_cohorts(conn)
        for code, codes in ORDERS.items():
            plan_id = ensure_booked_order(conn, code, codes, admin_id)
            summary["plans"][code] = plan_id
        for slot_code, (started, dispersed, note) in PROGRESS.items():
            upsert_progress(
                conn, slot_code=slot_code, started_minute=started,
                dispersed_minute=dispersed, note=note,
            )
            summary["progress"].append(slot_code)
        for slot_code, (reported, reason) in SUSPENSIONS.items():
            already = conn.execute(
                "SELECT 1 FROM wild_slot_suspensions WHERE slot_code=%s", (slot_code,),
            ).fetchone()
            if already is None:
                register_suspension(
                    conn, slot_code=slot_code, reported_minute=reported,
                    reason=reason, actor=admin_id,
                )
            summary["suspensions"].append(slot_code)

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
