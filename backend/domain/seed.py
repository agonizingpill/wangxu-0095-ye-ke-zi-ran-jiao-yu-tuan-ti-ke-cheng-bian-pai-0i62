"""December program board for the fictional North Gate nature center."""

from datetime import date


def seed(conn):
    lessons = (
        ("POND-LENS", "池岸放大观察", "pond", "water", ["water", "plants"], 8, 12, True),
        ("MESH-SIEVE", "细网与池中微栖地", "pond", "water", ["water", "plants"], 8, 13, True),
        ("SEED-FOLD", "种子指纹拓印", "lab", "plants", ["plants"], 7, 11, True),
        ("BARK-TRACE", "树皮触迹", "grove", "habitat", ["plants", "animals"], 8, 11, False),
        ("DARK-SCOPE", "显微镜水样计数", "lab", "water", ["water"], 12, 16, True),
        ("RIDGE-LICHEN", "山脊地衣样方", "ridge", "habitat", ["fieldwork"], 8, 13, False),
    )
    for row in lessons:
        conn.execute(
            """INSERT INTO wild_lessons(code,title,venue,theme,interest_tags,age_min,age_max,step_free)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            row,
        )
    session_day = date(2026, 12, 6)
    slots = (
        ("LENS-0900", "POND-LENS", 540, 575, 26, True),
        ("MESH-0940", "MESH-SIEVE", 580, 610, 24, True),
        ("SEED-0950", "SEED-FOLD", 590, 630, 26, True),
        ("LENS-1040", "POND-LENS", 640, 675, 26, False),
        ("BARK-1015", "BARK-TRACE", 615, 655, 23, True),
        ("SCOPE-1035", "DARK-SCOPE", 635, 680, 16, True),
        ("RIDGE-0800", "RIDGE-LICHEN", 480, 520, 24, True),
    )
    for code, lesson, starts, ends, capacity, active in slots:
        conn.execute(
            """INSERT INTO wild_slots(code,lesson_code,session_day,starts,ends,capacity,open)
               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (code, lesson, session_day, starts, ends, capacity, active),
        )
    conn.execute(
        """INSERT INTO wild_cohorts(code,school,session_day,party_size,youngest,oldest,
                   arrival_minute,departure_minute,step_free,interest_tags,lesson_count)
           VALUES ('HEMIAO-6','禾苗小学',%s,16,8,10,530,700,true,
                   ARRAY['water','plants'],2) ON CONFLICT DO NOTHING""",
        (session_day,),
    )
