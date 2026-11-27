-- ModelUsageRecorded 소비: 예약별 이벤트 사용량 합계, 처리 이벤트 ID 기록. 근거: ADR-0010

-- 이벤트 기록 사용량 합계 (입력 + 출력). used_tokens(쿼터 반영 사용량) = max(확정 보고값, recorded_tokens)
ALTER TABLE quota_reservation
    ADD COLUMN recorded_tokens bigint NOT NULL DEFAULT 0 CHECK (recorded_tokens >= 0);

-- 처리 완료 이벤트. event_id 중복 INSERT 0행 = 중복 전달 (사용량 갱신과 같은 트랜잭션)
CREATE TABLE processed_event (
    event_id       uuid        PRIMARY KEY,
    event_type     text        NOT NULL,
    reservation_id uuid        NOT NULL,
    processed_at   timestamptz NOT NULL
);
