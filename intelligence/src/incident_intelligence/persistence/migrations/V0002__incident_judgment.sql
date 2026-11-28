-- Incident, 상태 이력, 지문 방식별 판정 (P1-04)

CREATE TABLE incident (
    incident_id uuid PRIMARY KEY,
    method      text NOT NULL CHECK (method IN ('a1', 'a2', 'a2-location')),
    fingerprint text NOT NULL,
    run_id      text NOT NULL REFERENCES observation_run (run_id),
    status      text NOT NULL CHECK (
        status IN ('DETECTED', 'INVESTIGATING', 'UNDER_REVIEW', 'CONFIRMED', 'MITIGATED', 'RESOLVED')
    ),
    detected_at timestamptz NOT NULL,
    resolved_at timestamptz,
    repeat_of   uuid REFERENCES incident (incident_id)
);

-- 과거 Incident 정확 일치 검색 (A3 PostgreSQL). 지문 길이 제한 회피용 hash 색인
CREATE INDEX incident_fingerprint_idx ON incident USING hash (fingerprint);
CREATE INDEX incident_method_status_idx ON incident (method, status, resolved_at);

CREATE TABLE incident_status_history (
    id          bigserial PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES incident (incident_id) ON DELETE CASCADE,
    from_status text,
    to_status   text NOT NULL,
    reason      text NOT NULL,
    occurred_at timestamptz NOT NULL
);

CREATE TABLE judgment (
    judgment_id   uuid PRIMARY KEY,
    event_id      uuid NOT NULL REFERENCES event (event_id),
    method        text NOT NULL CHECK (method IN ('a1', 'a2', 'a2-location')),
    fingerprint   text NOT NULL,
    decision      text NOT NULL CHECK (decision IN ('NEW', 'REPEAT', 'ATTACHED', 'IGNORED')),
    incident_id   uuid REFERENCES incident (incident_id),
    repeat_of     uuid REFERENCES incident (incident_id),
    processing_ms double precision NOT NULL CHECK (processing_ms >= 0),
    llm_tokens    integer NOT NULL DEFAULT 0 CHECK (llm_tokens >= 0),
    judged_at     timestamptz NOT NULL,
    CONSTRAINT judgment_event_method_unique UNIQUE (event_id, method),
    CONSTRAINT judgment_incident_consistency CHECK (
        (decision = 'IGNORED' AND incident_id IS NULL AND repeat_of IS NULL)
        OR (decision IN ('NEW', 'ATTACHED') AND incident_id IS NOT NULL AND repeat_of IS NULL)
        OR (decision = 'REPEAT' AND incident_id IS NOT NULL AND repeat_of IS NOT NULL)
    )
);

CREATE INDEX judgment_method_idx ON judgment (method, decision);
