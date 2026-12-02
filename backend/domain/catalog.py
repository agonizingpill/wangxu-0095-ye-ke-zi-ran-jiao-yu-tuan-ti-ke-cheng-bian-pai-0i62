"""Read lesson metadata and derive the remaining capacity of each slot."""

_SLOT_DETAIL = """
    SELECT s.code,s.session_day,s.starts,s.ends,s.capacity,s.open,s.lesson_code,
           l.title,l.venue,l.theme,l.interest_tags,l.age_min,l.age_max,l.step_free,
           s.capacity - COALESCE((
               SELECT sum(headcount) FROM wild_reservations r
               WHERE r.slot_code=s.code AND r.released_at IS NULL
           ),0) AS remaining
    FROM wild_slots s JOIN wild_lessons l ON l.code=s.lesson_code
"""


def lessons(conn):
    return conn.execute("SELECT * FROM wild_lessons ORDER BY theme,code LIMIT 100").fetchall()


def slots_for_day(conn, day):
    return conn.execute(
        _SLOT_DETAIL + " WHERE s.session_day=%s ORDER BY s.starts,s.code",
        (day,),
    ).fetchall()


def slots_by_code(conn, codes):
    return conn.execute(
        _SLOT_DETAIL + " WHERE s.code=ANY(%s) ORDER BY s.starts,s.code",
        (codes,),
    ).fetchall()


def lock_slots(conn, codes):
    conn.execute(
        "SELECT code FROM wild_slots WHERE code=ANY(%s) ORDER BY code FOR UPDATE",
        (codes,),
    ).fetchall()
