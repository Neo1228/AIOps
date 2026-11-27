-- agent-orchestrator 스키마: 에이전트 정의, Agent Run, Agent Step, 상태 전이 이력. 근거: ADR-0008, design-conventions §4 저장 규칙

-- 에이전트 정의. 변경 API 미제공 (시드 migration 관리)
CREATE TABLE agent_definition (
    agent_id          uuid        PRIMARY KEY,
    name              text        NOT NULL,
    -- llm-gateway 모델 별칭
    model             text        NOT NULL,
    system_prompt     text        NOT NULL,
    -- 모델 제공·실행 허용 툴 이름
    allowed_tools     text[]      NOT NULL DEFAULT '{}',
    -- Run 하나의 최대 스텝 수 (MODEL_CALL + TOOL_CALL)
    max_steps         integer     NOT NULL CHECK (max_steps >= 1),
    max_output_tokens integer     NOT NULL CHECK (max_output_tokens >= 1),
    -- Run 시작 시 쿼터 예약 토큰 수 (예상 입력 + 출력)
    reserved_tokens   bigint      NOT NULL CHECK (reserved_tokens >= 1),
    created_at        timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT agent_definition_name_uk UNIQUE (name)
);

-- Agent Run. 상태 전이: 조건부 UPDATE (status, version 비교). 입력 메시지 원문 미저장 (요청 지문만)
CREATE TABLE agent_run (
    run_id              uuid        PRIMARY KEY,
    workspace_id        uuid        NOT NULL,
    agent_id            uuid        NOT NULL REFERENCES agent_definition (agent_id),
    conversation_id     uuid        NOT NULL,
    message_id          uuid        NOT NULL,
    idempotency_key     text        NOT NULL,
    request_fingerprint text        NOT NULL,
    status              text        NOT NULL,
    incomplete_reason   text,
    error_code          text,
    error_message       text,
    reservation_id      uuid,
    output              text,
    created_at          timestamptz NOT NULL,
    completed_at        timestamptz,
    -- 마지막 전이 시각
    updated_at          timestamptz NOT NULL,
    version             bigint      NOT NULL DEFAULT 0,
    CONSTRAINT agent_run_status_ck CHECK (status IN (
        'QUEUED', 'QUOTA_RESERVED', 'IN_PROGRESS', 'OUTCOME_UNKNOWN',
        'COMPLETED', 'FAILED', 'INCOMPLETE', 'REJECTED', 'CANCELLED')),
    CONSTRAINT agent_run_incomplete_reason_ck CHECK (
        (status = 'INCOMPLETE') = (incomplete_reason IS NOT NULL)
        AND (incomplete_reason IS NULL OR incomplete_reason IN ('MAX_STEPS_EXCEEDED'))),
    CONSTRAINT agent_run_error_ck CHECK ((error_code IS NULL) = (error_message IS NULL)),
    CONSTRAINT agent_run_completed_at_ck CHECK (
        (status IN ('COMPLETED', 'FAILED', 'INCOMPLETE', 'REJECTED', 'CANCELLED')) = (completed_at IS NOT NULL)),
    CONSTRAINT agent_run_idempotency_key_uk UNIQUE (idempotency_key)
);

-- 대사(reconcile) 대상 조회: 결과 불명 Run
CREATE INDEX agent_run_outcome_unknown_idx ON agent_run (created_at) WHERE status = 'OUTCOME_UNKNOWN';

-- Agent Step. 재시도 시 새 스텝 (기존 스텝 상태 불변)
CREATE TABLE agent_step (
    step_id       uuid        PRIMARY KEY,
    run_id        uuid        NOT NULL REFERENCES agent_run (run_id),
    sequence      integer     NOT NULL CHECK (sequence >= 1),
    kind          text        NOT NULL,
    status        text        NOT NULL,
    -- MODEL_CALL 응답 모델 (업스트림 모델 이름)
    model         text,
    tool_name     text,
    -- 모델 응답의 툴 호출 ID
    tool_call_id  text,
    -- llm-gateway·tool-runtime 호출 ID
    invocation_id uuid,
    input_tokens  bigint      NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens bigint      NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    error_code    text,
    error_message text,
    started_at    timestamptz NOT NULL,
    completed_at  timestamptz,
    CONSTRAINT agent_step_kind_ck CHECK (kind IN ('MODEL_CALL', 'TOOL_CALL')),
    CONSTRAINT agent_step_status_ck CHECK (status IN ('IN_PROGRESS', 'COMPLETED', 'FAILED', 'TIMED_OUT')),
    CONSTRAINT agent_step_tool_ck CHECK (
        (kind = 'TOOL_CALL') = (tool_name IS NOT NULL AND tool_call_id IS NOT NULL)),
    CONSTRAINT agent_step_error_ck CHECK ((error_code IS NULL) = (error_message IS NULL)),
    CONSTRAINT agent_step_completed_at_ck CHECK ((status = 'IN_PROGRESS') = (completed_at IS NULL)),
    CONSTRAINT agent_step_sequence_uk UNIQUE (run_id, sequence)
);

-- Run 상태 전이 이력. from_status NULL = 생성. reason = 전이를 일으킨 동작(operationId) 또는 오류 코드
CREATE TABLE agent_run_status_history (
    id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      uuid        NOT NULL REFERENCES agent_run (run_id),
    from_status text,
    to_status   text        NOT NULL,
    reason      text,
    occurred_at timestamptz NOT NULL,
    trace_id    text
);

CREATE INDEX agent_run_status_history_run_idx ON agent_run_status_history (run_id, occurred_at);

-- Step 상태 전이 이력
CREATE TABLE agent_step_status_history (
    id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    step_id     uuid        NOT NULL REFERENCES agent_step (step_id),
    from_status text,
    to_status   text        NOT NULL,
    reason      text,
    occurred_at timestamptz NOT NULL,
    trace_id    text
);

CREATE INDEX agent_step_status_history_step_idx ON agent_step_status_history (step_id, occurred_at);
