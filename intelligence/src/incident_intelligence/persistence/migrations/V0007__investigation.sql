-- Investigation 실행 상태·lease·단계 기록 (P4-01). Incident 업무 상태(incident.status)와 별개 (PROJECT.md §5.1, §11.2)
-- 상태 머신: PENDING → RUNNING → COMPLETED | DEFERRED | FAILED, RUNNING → PENDING(lease 만료 복구)

CREATE TABLE investigation (
    investigation_id    uuid PRIMARY KEY,
    -- a7 Incident 재판정(classify --reset)으로 Incident 삭제 시 함께 삭제 (Incident ID가 바뀌어 연결 무의미)
    incident_id         uuid NOT NULL REFERENCES incident (incident_id) ON DELETE CASCADE,
    run_id              text NOT NULL,
    incident_started_at timestamptz NOT NULL,
    mode                text NOT NULL CHECK (mode IN ('safe', 'a0')),
    label               text NOT NULL CHECK (label <> ''),
    status              text NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'DEFERRED', 'FAILED')),
    attempt             integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    lease_owner         text,
    lease_expires_at    timestamptz,
    -- 분석 측 장애 주입 설정 (FaultProfile.to_mapping), 복구 재실행에도 같은 설정
    fault_profile       jsonb,
    -- 실행 설정 (라운드 상한, 모델 이름)
    settings            jsonb NOT NULL DEFAULT '{}',
    -- Decision 출력 기록 (InvestigationDecision.to_dict)
    decision            jsonb,
    created_at          timestamptz NOT NULL,
    updated_at          timestamptz NOT NULL,
    CONSTRAINT investigation_lease CHECK (
        (status = 'RUNNING') = (lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
    ),
    CONSTRAINT investigation_decision CHECK (
        (status IN ('COMPLETED', 'DEFERRED', 'FAILED')) = (decision IS NOT NULL)
    ),
    CONSTRAINT investigation_attempt CHECK (status = 'PENDING' OR attempt >= 1)
);

-- 복구 대상 조회 (status = RUNNING AND lease_expires_at <= now)
CREATE INDEX investigation_status_lease_idx ON investigation (status, lease_expires_at);
CREATE INDEX investigation_label_idx ON investigation (label, created_at);

CREATE TABLE investigation_step (
    investigation_id uuid NOT NULL REFERENCES investigation (investigation_id) ON DELETE CASCADE,
    attempt          integer NOT NULL CHECK (attempt >= 1),
    seq              integer NOT NULL CHECK (seq >= 1),
    kind             text NOT NULL CHECK (kind IN ('CONTEXT', 'PLAN', 'TOOL', 'VALIDATE', 'DECIDE')),
    tool             text,
    input            jsonb NOT NULL DEFAULT '{}',
    outcome          text NOT NULL CHECK (outcome IN ('OK', 'NOT_FOUND', 'TIMEOUT', 'ERROR', 'REJECTED', 'INVALID')),
    error            text,
    output           jsonb,
    duration_ms      double precision NOT NULL CHECK (duration_ms >= 0),
    llm_tokens       integer NOT NULL DEFAULT 0 CHECK (llm_tokens >= 0),
    recorded_at      timestamptz NOT NULL,
    PRIMARY KEY (investigation_id, attempt, seq),
    CONSTRAINT investigation_step_tool CHECK ((kind = 'TOOL') = (tool IS NOT NULL))
);

CREATE TABLE investigation_status_history (
    id               bigserial PRIMARY KEY,
    investigation_id uuid NOT NULL REFERENCES investigation (investigation_id) ON DELETE CASCADE,
    from_status      text,
    to_status        text NOT NULL,
    reason           text NOT NULL,
    occurred_at      timestamptz NOT NULL
);

CREATE INDEX investigation_status_history_idx ON investigation_status_history (investigation_id, id);
