-- 研学团中途续排：报停记录、已开课进度、续排/换课台账，以及课单位次的生命周期。

-- 报停记录：某班次被临时停开，reported_minute 为馆方登记报停的时刻（自零点分钟数）。
CREATE TABLE wild_slot_suspensions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slot_code text NOT NULL REFERENCES wild_slots(code),
    session_day date NOT NULL,
    reported_minute smallint NOT NULL CHECK (reported_minute BETWEEN 0 AND 1439),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 2 AND 160),
    reported_by bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (slot_code)
);

-- 已开课进度：标记照留的班次及其实际散场时刻（缺省回落到班次 ends）。
CREATE TABLE wild_slot_progress (
    slot_code text PRIMARY KEY REFERENCES wild_slots(code),
    started_minute smallint NOT NULL CHECK (started_minute BETWEEN 0 AND 1439),
    dispersed_minute smallint CHECK (dispersed_minute BETWEEN 0 AND 1440),
    note text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 续排台账：一次续排一条；applied 记录实际换座，shortfall 表示排不齐原定节数、原单原座保留。
CREATE TABLE wild_plan_continuations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plan_id bigint NOT NULL REFERENCES wild_plans(id),
    idempotency_key text,
    status text NOT NULL CHECK (status IN ('applied', 'shortfall')),
    anchor_slot_code text REFERENCES wild_slots(code),
    report_minute smallint CHECK (report_minute BETWEEN 0 AND 1439),
    dispersal_minute smallint CHECK (dispersal_minute BETWEEN 0 AND 1440),
    origin_minute smallint CHECK (origin_minute BETWEEN 0 AND 1440),
    kept_codes text[] NOT NULL DEFAULT '{}',
    removed_codes text[] NOT NULL DEFAULT '{}',
    added_codes text[] NOT NULL DEFAULT '{}',
    result_codes text[] NOT NULL DEFAULT '{}',
    kept_count smallint NOT NULL DEFAULT 0 CHECK (kept_count >= 0),
    original_count smallint NOT NULL CHECK (original_count BETWEEN 2 AND 3),
    score numeric(10, 3),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    requested_by bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX wild_continuation_idem_key
    ON wild_plan_continuations(idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX wild_continuation_plan ON wild_plan_continuations(plan_id, id DESC);

-- 课单内班次生命周期：current 为当前课单，removed 为换下留痕（座位记录保留并置 released_at）。
ALTER TABLE wild_plan_slots ADD COLUMN status text NOT NULL DEFAULT 'current'
    CHECK (status IN ('current', 'removed'));
ALTER TABLE wild_plan_slots ADD COLUMN origin text NOT NULL DEFAULT 'original'
    CHECK (origin IN ('original', 'added'));
ALTER TABLE wild_plan_slots ADD COLUMN removed_at timestamptz;
ALTER TABLE wild_plan_slots ADD COLUMN continuation_id bigint
    REFERENCES wild_plan_continuations(id);

-- 续排重排位次时允许在同一事务内临时换位，提交时再校验 (plan_id, position) 唯一。
ALTER TABLE wild_plan_slots DROP CONSTRAINT wild_plan_slots_plan_id_position_key;
ALTER TABLE wild_plan_slots
    ADD CONSTRAINT wild_plan_slots_plan_id_position_key
    UNIQUE (plan_id, position) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE wild_plan_slots ALTER COLUMN position DROP NOT NULL;
CREATE INDEX wild_plan_slots_current ON wild_plan_slots(plan_id, position)
    WHERE status = 'current';
