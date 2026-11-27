-- 메시지 결과 미확인 상태와 최초 응답 HTTP 상태. 근거: design-conventions §4 저장 규칙
-- OUTCOME_UNKNOWN: 하위 응답 시간 초과로 Agent Run 결과를 알 수 없는 어시스턴트 메시지. 오류·종료 시각 보유, 대사로 COMPLETED | FAILED 확정
-- error_http_status: 실패·결과 미확인 응답의 최초 HTTP 상태 (멱등 재전송 시 같은 상태로 응답). NULL = 이전 행, 오류 코드의 대표 상태로 대체

ALTER TABLE message ADD COLUMN error_http_status integer;

ALTER TABLE message
    ADD CONSTRAINT message_error_http_status_range_ck
        CHECK (error_http_status IS NULL OR error_http_status BETWEEN 400 AND 599),
    ADD CONSTRAINT message_error_http_status_ck
        CHECK (error_http_status IS NULL OR error_code IS NOT NULL);

ALTER TABLE message
    DROP CONSTRAINT message_status_ck,
    DROP CONSTRAINT message_completed_at_ck,
    DROP CONSTRAINT message_error_ck;

ALTER TABLE message
    ADD CONSTRAINT message_status_ck
        CHECK (status IN ('ACCEPTED', 'IN_PROGRESS', 'OUTCOME_UNKNOWN', 'COMPLETED', 'FAILED')),
    ADD CONSTRAINT message_completed_at_ck
        CHECK ((status IN ('COMPLETED', 'FAILED', 'OUTCOME_UNKNOWN')) = (completed_at IS NOT NULL)),
    ADD CONSTRAINT message_error_ck
        CHECK ((status IN ('FAILED', 'OUTCOME_UNKNOWN')) = (error_code IS NOT NULL AND error_message IS NOT NULL));

ALTER TABLE message_status_history
    DROP CONSTRAINT message_status_history_from_ck,
    DROP CONSTRAINT message_status_history_to_ck;

ALTER TABLE message_status_history
    ADD CONSTRAINT message_status_history_from_ck
        CHECK (from_status IS NULL
               OR from_status IN ('ACCEPTED', 'IN_PROGRESS', 'OUTCOME_UNKNOWN', 'COMPLETED', 'FAILED')),
    ADD CONSTRAINT message_status_history_to_ck
        CHECK (to_status IN ('ACCEPTED', 'IN_PROGRESS', 'OUTCOME_UNKNOWN', 'COMPLETED', 'FAILED'));
