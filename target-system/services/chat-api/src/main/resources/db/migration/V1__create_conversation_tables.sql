-- chat-api 스키마: 대화, 메시지, 메시지 상태 전이 이력. 근거: ADR-0009, design-conventions §4 저장 규칙

-- 대화. 멱등 키 범위: 서비스 전역
CREATE TABLE conversation (
    conversation_id uuid        PRIMARY KEY,
    workspace_id    uuid        NOT NULL,
    agent_id        uuid        NOT NULL,
    title           text        CHECK (title IS NULL OR char_length(title) <= 200),
    idempotency_key text        NOT NULL,
    created_at      timestamptz NOT NULL,
    CONSTRAINT conversation_idempotency_key_uk UNIQUE (idempotency_key)
);

-- 메시지. 사용자 메시지: ACCEPTED + 멱등 키. 어시스턴트 메시지: IN_PROGRESS → COMPLETED | FAILED + 응답 대상 사용자 메시지
-- 상태 전이: 조건부 UPDATE (status, version 비교). sequence_number: 같은 생성 시각의 순서 결정, 페이지 커서 보조 키
CREATE TABLE message (
    message_id          uuid        PRIMARY KEY,
    sequence_number     bigint      GENERATED ALWAYS AS IDENTITY,
    conversation_id     uuid        NOT NULL REFERENCES conversation (conversation_id),
    role                text        NOT NULL,
    status              text        NOT NULL,
    content             text,
    run_id              uuid,
    error_code          text,
    error_message       text,
    idempotency_key     text,
    reply_to_message_id uuid        REFERENCES message (message_id),
    created_at          timestamptz NOT NULL,
    completed_at        timestamptz,
    version             bigint      NOT NULL DEFAULT 0,
    CONSTRAINT message_role_ck CHECK (role IN ('USER', 'ASSISTANT')),
    CONSTRAINT message_status_ck CHECK (status IN ('ACCEPTED', 'IN_PROGRESS', 'COMPLETED', 'FAILED')),
    CONSTRAINT message_role_status_ck
        CHECK ((role = 'USER') = (status = 'ACCEPTED')),
    CONSTRAINT message_completed_at_ck
        CHECK ((status IN ('COMPLETED', 'FAILED')) = (completed_at IS NOT NULL)),
    CONSTRAINT message_error_ck
        CHECK ((status = 'FAILED') = (error_code IS NOT NULL AND error_message IS NOT NULL)),
    CONSTRAINT message_user_key_ck
        CHECK ((role = 'USER') = (idempotency_key IS NOT NULL)),
    CONSTRAINT message_reply_to_ck
        CHECK ((role = 'ASSISTANT') = (reply_to_message_id IS NOT NULL)),
    CONSTRAINT message_idempotency_key_uk UNIQUE (conversation_id, idempotency_key),
    CONSTRAINT message_reply_to_uk UNIQUE (reply_to_message_id)
);

-- 대화 메시지 목록·맥락 조회 (생성 시각, 순번 오름차순)
CREATE INDEX message_conversation_order_idx ON message (conversation_id, created_at, sequence_number);

-- 메시지 상태 전이 이력. from_status NULL = 생성. reason = 전이를 일으킨 동작(operationId)
CREATE TABLE message_status_history (
    id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id  uuid        NOT NULL REFERENCES message (message_id),
    from_status text,
    to_status   text        NOT NULL,
    reason      text,
    occurred_at timestamptz NOT NULL,
    trace_id    text,
    CONSTRAINT message_status_history_from_ck
        CHECK (from_status IS NULL OR from_status IN ('ACCEPTED', 'IN_PROGRESS', 'COMPLETED', 'FAILED')),
    CONSTRAINT message_status_history_to_ck
        CHECK (to_status IN ('ACCEPTED', 'IN_PROGRESS', 'COMPLETED', 'FAILED'))
);

CREATE INDEX message_status_history_message_idx ON message_status_history (message_id, occurred_at);
