CREATE TABLE wild_cohorts (
    code text PRIMARY KEY CHECK (code ~ '^[A-Z][A-Z0-9-]{2,23}$'),
    school text NOT NULL CHECK (char_length(school) BETWEEN 2 AND 80),
    session_day date NOT NULL,
    party_size smallint NOT NULL CHECK (party_size BETWEEN 3 AND 48),
    youngest smallint NOT NULL CHECK (youngest BETWEEN 5 AND 18),
    oldest smallint NOT NULL CHECK (oldest BETWEEN youngest AND 18),
    arrival_minute smallint NOT NULL CHECK (arrival_minute BETWEEN 0 AND 1425),
    departure_minute smallint NOT NULL CHECK (departure_minute BETWEEN arrival_minute + 45 AND 1440),
    step_free boolean NOT NULL,
    interest_tags text[] NOT NULL CHECK (
        cardinality(interest_tags) BETWEEN 1 AND 4
        AND interest_tags <@ ARRAY['water','plants','animals','fieldwork']::text[]
    ),
    lesson_count smallint NOT NULL CHECK (lesson_count IN (2,3)),
    requested_by bigint REFERENCES users(id)
);
