CREATE TABLE wild_plans (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cohort_code text NOT NULL REFERENCES wild_cohorts(code),
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued','review','shortfall','booked','released')),
    ranking jsonb,
    booked_by bigint REFERENCES users(id),
    booked_at timestamptz,
    released_by bigint REFERENCES users(id),
    released_at timestamptz,
    release_reason text,
    CHECK ((state='queued') = (ranking IS NULL)),
    CHECK ((state IN ('booked','released')) = (booked_at IS NOT NULL)),
    CHECK ((state='released') = (released_at IS NOT NULL AND release_reason IS NOT NULL))
);
CREATE UNIQUE INDEX wild_one_booking_per_cohort ON wild_plans(cohort_code) WHERE state='booked';

CREATE TABLE wild_plan_slots (
    plan_id bigint NOT NULL REFERENCES wild_plans(id),
    slot_code text NOT NULL REFERENCES wild_slots(code),
    position smallint NOT NULL CHECK (position BETWEEN 1 AND 3),
    relevance numeric(6,3) NOT NULL CHECK (relevance >= 0),
    PRIMARY KEY (plan_id,slot_code),
    UNIQUE (plan_id,position)
);

CREATE TABLE wild_reservations (
    plan_id bigint NOT NULL,
    slot_code text NOT NULL,
    headcount smallint NOT NULL CHECK (headcount > 0),
    released_at timestamptz,
    PRIMARY KEY (plan_id,slot_code),
    FOREIGN KEY (plan_id,slot_code) REFERENCES wild_plan_slots(plan_id,slot_code)
);
CREATE INDEX wild_active_capacity ON wild_reservations(slot_code) WHERE released_at IS NULL;
