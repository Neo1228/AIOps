-- 감지·분류 자동화 감사 기록 (P7-01·P7-02, ADR-0015). 자동 결정과 사람 호출 전부 1행
-- stage DETECT: 감시자 이상 감지 → 알림 큐 등록 (action ALERT, subject = 알림 멱등 키, reason = 신호)
-- stage TRIAGE: Incident 자동 분류 (subject = incident:<id> | deferred:<group_key>)
--   PAGE(NEW_SIGNATURE | DEFERRED) = 사람 호출, AUTO_CLOSE(REPEAT_SIGNATURE) = 반복 원인 자동 종료
-- signature = a7 원인 후보 키 (같은 원인 최초 Incident 판단 기준)

CREATE TABLE automation_decision (
    id          bigserial PRIMARY KEY,
    stage       text NOT NULL CHECK (stage IN ('DETECT', 'TRIAGE')),
    subject     text NOT NULL,
    action      text NOT NULL CHECK (action IN ('ALERT', 'PAGE', 'AUTO_CLOSE')),
    reason      text NOT NULL,
    actor       text NOT NULL,
    incident_id uuid REFERENCES alert_incident (incident_id),
    group_key   text,
    signature   text,
    repeat_of   uuid REFERENCES alert_incident (incident_id),
    detail      jsonb NOT NULL DEFAULT '{}',
    decided_at  timestamptz NOT NULL,
    CONSTRAINT automation_decision_subject_unique UNIQUE (stage, subject),
    CONSTRAINT automation_decision_stage_action CHECK ((stage = 'DETECT') = (action = 'ALERT')),
    CONSTRAINT automation_decision_repeat CHECK ((action = 'AUTO_CLOSE') = (repeat_of IS NOT NULL))
);

CREATE INDEX automation_decision_signature_idx ON automation_decision (signature, decided_at) WHERE stage = 'TRIAGE';
CREATE INDEX automation_decision_incident_idx ON automation_decision (incident_id) WHERE incident_id IS NOT NULL;

-- 실시간 근거 연결 방식 추가: 이상 구간 이상 trace 다수 후보 (monitoring.domain.window_evidence)
ALTER TABLE event_evidence DROP CONSTRAINT event_evidence_trace_link_check;
ALTER TABLE event_evidence ADD CONSTRAINT event_evidence_trace_link_check
    CHECK (trace_link IN ('EVENT_TRACE_ID', 'EDGE_SPAN_TIME_MATCH', 'ANOMALY_WINDOW'));
