-- usage-service 스키마: 토큰 쿼터, 쿼터 예약, 예약 상태 전이 이력. 근거: ADR-0004, design-conventions §4 저장 규칙

-- 워크스페이스 토큰 쿼터. 워크스페이스당 1행 (기간 갱신 미구현)
CREATE TABLE token_quota (
    workspace_id    uuid        PRIMARY KEY,
    period_start    timestamptz NOT NULL,
    period_end      timestamptz NOT NULL,
    limit_tokens    bigint      NOT NULL CHECK (limit_tokens >= 0),
    -- 확정(capture) 실제 사용량 합계. 예약량 초과 사용 시 한도 초과 가능 → 잔여량은 0 하한
    used_tokens     bigint      NOT NULL DEFAULT 0 CHECK (used_tokens >= 0),
    -- RESERVED 상태 예약 합계
    reserved_tokens bigint      NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
    version         bigint      NOT NULL DEFAULT 0,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT token_quota_period_ck CHECK (period_end > period_start)
);

-- 쿼터 예약. 상태 전이: 조건부 UPDATE (status, version 비교)
CREATE TABLE quota_reservation (
    reservation_id  uuid        PRIMARY KEY,
    workspace_id    uuid        NOT NULL REFERENCES token_quota (workspace_id),
    run_id          uuid        NOT NULL,
    idempotency_key text        NOT NULL,
    status          text        NOT NULL,
    reserved_tokens bigint      NOT NULL CHECK (reserved_tokens >= 1),
    used_tokens     bigint      NOT NULL DEFAULT 0 CHECK (used_tokens >= 0),
    expires_at      timestamptz NOT NULL,
    created_at      timestamptz NOT NULL,
    closed_at       timestamptz,
    version         bigint      NOT NULL DEFAULT 0,
    CONSTRAINT quota_reservation_status_ck CHECK (status IN ('RESERVED', 'CAPTURED', 'RELEASED', 'EXPIRED')),
    CONSTRAINT quota_reservation_closed_at_ck CHECK ((status = 'RESERVED') = (closed_at IS NULL)),
    CONSTRAINT quota_reservation_idempotency_key_uk UNIQUE (idempotency_key)
);

-- 정리 작업(sweeper)의 만료 대상 조회
CREATE INDEX quota_reservation_expires_at_idx ON quota_reservation (expires_at) WHERE status = 'RESERVED';

-- 예약 상태 전이 이력. from_status NULL = 생성. reason = 전이를 일으킨 동작(operationId)
CREATE TABLE quota_reservation_status_history (
    id             bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reservation_id uuid        NOT NULL REFERENCES quota_reservation (reservation_id),
    from_status    text,
    to_status      text        NOT NULL,
    reason         text,
    occurred_at    timestamptz NOT NULL,
    trace_id       text,
    CONSTRAINT quota_reservation_status_history_from_ck
        CHECK (from_status IS NULL OR from_status IN ('RESERVED', 'CAPTURED', 'RELEASED', 'EXPIRED')),
    CONSTRAINT quota_reservation_status_history_to_ck
        CHECK (to_status IN ('RESERVED', 'CAPTURED', 'RELEASED', 'EXPIRED'))
);

CREATE INDEX quota_reservation_status_history_reservation_idx
    ON quota_reservation_status_history (reservation_id, occurred_at);
