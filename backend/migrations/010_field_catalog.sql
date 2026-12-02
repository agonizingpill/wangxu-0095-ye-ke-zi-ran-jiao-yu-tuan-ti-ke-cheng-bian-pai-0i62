CREATE TABLE wild_lessons (
    code text PRIMARY KEY,
    title text NOT NULL,
    venue text NOT NULL CHECK (venue IN ('pond','lab','grove','ridge')),
    theme text NOT NULL CHECK (theme IN ('water','plants','habitat')),
    interest_tags text[] NOT NULL CHECK (cardinality(interest_tags) BETWEEN 1 AND 4),
    age_min smallint NOT NULL CHECK (age_min BETWEEN 5 AND 18),
    age_max smallint NOT NULL CHECK (age_max BETWEEN age_min AND 18),
    step_free boolean NOT NULL
);

CREATE TABLE wild_slots (
    code text PRIMARY KEY,
    lesson_code text NOT NULL REFERENCES wild_lessons(code),
    session_day date NOT NULL,
    starts smallint NOT NULL CHECK (starts BETWEEN 0 AND 1439),
    ends smallint NOT NULL CHECK (ends BETWEEN starts + 15 AND 1440),
    capacity smallint NOT NULL CHECK (capacity BETWEEN 1 AND 48),
    open boolean NOT NULL DEFAULT true,
    UNIQUE (lesson_code, session_day, starts)
);
CREATE INDEX wild_slot_day_window ON wild_slots(session_day,starts,ends);
