"""Register cohort requirements before planning or booking field sessions."""

from core.errors import DomainError


def by_code(conn, code, *, lock=False):
    command = "SELECT * FROM wild_cohorts WHERE code=%s"
    group = conn.execute(command + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if group is None:
        raise DomainError(404, "团体需求未登记")
    return group


def register(conn, group, actor):
    row = conn.execute(
        """INSERT INTO wild_cohorts(code,school,session_day,party_size,youngest,oldest,
                   arrival_minute,departure_minute,step_free,interest_tags,lesson_count,requested_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
           RETURNING code,school,session_day,party_size,lesson_count""",
        (
            group.code, group.school, group.session_day, group.party_size, group.youngest,
            group.oldest, group.arrival_minute, group.departure_minute, group.step_free,
            sorted(tag.value for tag in group.interest_tags), group.lesson_count, actor,
        ),
    ).fetchone()
    if row is None:
        raise DomainError(409, "团体编号已登记")
    return row
