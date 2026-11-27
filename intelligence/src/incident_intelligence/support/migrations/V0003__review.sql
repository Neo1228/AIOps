-- 담당자 검토 기록 (P1-05). 판정 1건당 검토 1건

CREATE TABLE review (
    review_id   uuid PRIMARY KEY,
    judgment_id uuid NOT NULL UNIQUE REFERENCES judgment (judgment_id),
    outcome     text NOT NULL CHECK (outcome IN ('CONFIRMED', 'REJECTED')),
    reason      text NOT NULL CHECK (length(btrim(reason)) > 0),
    reviewer    text NOT NULL,
    started_at  timestamptz NOT NULL,
    ended_at    timestamptz NOT NULL,
    CONSTRAINT review_time_order CHECK (ended_at >= started_at)
);
