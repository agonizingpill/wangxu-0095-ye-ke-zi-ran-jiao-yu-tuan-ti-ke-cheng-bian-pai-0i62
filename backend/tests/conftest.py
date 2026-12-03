import os

# Test environment defaults (override with DATABASE_URL etc. when running).
os.environ.setdefault(
    "DATABASE_URL", "postgresql://wangxu@127.0.0.1:17894/wangxu_test",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("PROJECT_ID", "wangxu-test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-at-least-32-characters-long")

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import pytest

from core.bootstrap import migrate


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    migrate()
    yield


def _truncate_all(conn):
    rows = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' "
        "AND tablename <> 'schema_migrations'"
    ).fetchall()
    names = [row["tablename"] for row in rows]
    if names:
        conn.execute(
            "TRUNCATE TABLE " + ", ".join(f'"{name}"' for name in names)
            + " RESTART IDENTITY CASCADE"
        )
    conn.commit()


@pytest.fixture
def db():
    conn = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
    _truncate_all(conn)
    yield conn
    conn.rollback()
    conn.close()


def make_user(conn, username="admin-test", role="admin"):
    return conn.execute(
        "INSERT INTO users(username,password,role) VALUES (%s,'not-a-real-hash',%s) "
        "RETURNING id",
        (username, role),
    ).fetchone()["id"]


def insert_cohort(conn, code, **overrides):
    values = dict(
        school="测试团体", session_day="2026-12-06", party_size=10, youngest=8, oldest=11,
        arrival_minute=450, departure_minute=720, step_free=False,
        interest_tags=["water", "plants"], lesson_count=2,
    )
    values.update(overrides)
    values["code"] = code
    conn.execute(
        """INSERT INTO wild_cohorts(code,school,session_day,party_size,youngest,oldest,
               arrival_minute,departure_minute,step_free,interest_tags,lesson_count)
           VALUES (%(code)s,%(school)s,%(session_day)s,%(party_size)s,%(youngest)s,%(oldest)s,
                   %(arrival_minute)s,%(departure_minute)s,%(step_free)s,
                   %(interest_tags)s,%(lesson_count)s)""",
        values,
    )
    return values


def insert_catalog_row(conn, code, lesson_code, title, venue, theme, tags,
                       age_min, age_max, step_free, day, starts, ends, capacity, open_=True):
    conn.execute(
        """INSERT INTO wild_lessons(code,title,venue,theme,interest_tags,age_min,age_max,step_free)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (code) DO NOTHING""",
        (lesson_code, title, venue, theme, tags, age_min, age_max, step_free),
    )
    conn.execute(
        """INSERT INTO wild_slots(code,lesson_code,session_day,starts,ends,capacity,open)
           VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (code, lesson_code, day, starts, ends, capacity, open_),
    )


def create_booked_order(conn, cohort_code, codes, actor_id, *, state="booked"):
    """Insert a confirmed order through the real book() validation path."""
    from domain.bookings import book
    from domain.relevance import relevance

    group = conn.execute("SELECT * FROM wild_cohorts WHERE code=%s", (cohort_code,)).fetchone()
    plan_id = conn.execute(
        "INSERT INTO wild_plans(cohort_code,state,ranking) "
        "VALUES (%s,'review',%s) RETURNING id",
        (cohort_code, Jsonb({"test": True})),
    ).fetchone()["id"]
    rows = conn.execute(
        """SELECT s.*, l.interest_tags,l.age_min,l.age_max,l.step_free,l.theme,l.venue
           FROM wild_slots s JOIN wild_lessons l ON l.code=s.lesson_code
           WHERE s.code = ANY(%s)""",
        (codes,),
    ).fetchall()
    by_code = {row["code"]: row for row in rows}
    for position, code in enumerate(codes, start=1):
        conn.execute(
            "INSERT INTO wild_plan_slots(plan_id,slot_code,position,relevance) "
            "VALUES (%s,%s,%s,%s)",
            (plan_id, code, position, relevance(by_code[code], group)),
        )
    if state == "booked":
        book(conn, plan_id, actor_id)
    return plan_id
