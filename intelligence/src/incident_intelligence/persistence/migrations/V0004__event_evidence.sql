-- Event별 원인 후보·근거(P2-01·P2-02)와 a7 지문 방식·판단 보류(P2-03)

CREATE TABLE event_evidence (
    event_id             uuid PRIMARY KEY REFERENCES event (event_id) ON DELETE CASCADE,
    run_id               text NOT NULL REFERENCES observation_run (run_id),
    kind                 text NOT NULL CHECK (kind IN ('TRACE', 'METRIC', 'NONE')),
    candidate_service    text,
    candidate_operation  text,
    candidate_error_type text,
    trace_id             text,
    trace_link           text CHECK (trace_link IN ('EVENT_TRACE_ID', 'EDGE_SPAN_TIME_MATCH')),
    -- 엣지 → 원인 후보 span 경로 [{span_id, service, name, duration_ms, error}]
    span_path            jsonb NOT NULL DEFAULT '[]',
    -- Event 시각 구간 지표 신호 [{kind, service, location, series, value}]
    metric_signals       jsonb NOT NULL DEFAULT '[]',
    absence_reason       text,
    processing_ms        double precision NOT NULL CHECK (processing_ms >= 0),
    collected_at         timestamptz NOT NULL,
    CONSTRAINT event_evidence_candidate CHECK (
        (kind = 'NONE' AND candidate_service IS NULL AND absence_reason IS NOT NULL)
        OR (kind <> 'NONE' AND candidate_service IS NOT NULL AND candidate_operation IS NOT NULL
            AND candidate_error_type IS NOT NULL)
    ),
    CONSTRAINT event_evidence_trace CHECK (kind <> 'TRACE' OR trace_id IS NOT NULL)
);

CREATE INDEX event_evidence_run_idx ON event_evidence (run_id);

-- 판정 시점의 근거 요약 (내보내기 root_cause_candidate·evidence_ref). 근거 미사용 방식은 NULL
ALTER TABLE judgment ADD COLUMN evidence jsonb;

ALTER TABLE incident DROP CONSTRAINT incident_method_check;
ALTER TABLE incident ADD CONSTRAINT incident_method_check
    CHECK (method IN ('a1', 'a2', 'a2-location', 'a7'));

ALTER TABLE judgment DROP CONSTRAINT judgment_method_check;
ALTER TABLE judgment ADD CONSTRAINT judgment_method_check
    CHECK (method IN ('a1', 'a2', 'a2-location', 'a7'));

ALTER TABLE judgment DROP CONSTRAINT judgment_decision_check;
ALTER TABLE judgment ADD CONSTRAINT judgment_decision_check
    CHECK (decision IN ('NEW', 'REPEAT', 'ATTACHED', 'IGNORED', 'DEFERRED'));

ALTER TABLE judgment DROP CONSTRAINT judgment_incident_consistency;
ALTER TABLE judgment ADD CONSTRAINT judgment_incident_consistency CHECK (
    (decision IN ('IGNORED', 'DEFERRED') AND incident_id IS NULL AND repeat_of IS NULL)
    OR (decision IN ('NEW', 'ATTACHED') AND incident_id IS NOT NULL AND repeat_of IS NULL)
    OR (decision = 'REPEAT' AND incident_id IS NOT NULL AND repeat_of IS NOT NULL)
);
