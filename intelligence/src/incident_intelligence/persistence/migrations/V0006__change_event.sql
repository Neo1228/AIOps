-- 변경 기록 (P3-01): 실행별 변경 기록(changes.jsonl)과 SSM 파라미터 이력에서 수집한 설정 변경.
-- 형식: contracts/events/configuration-change.v1.schema.json. 같은 변경 판정(kind·key·version + 시각 차)은 수집 단계 규칙

CREATE TABLE change_event (
    change_id      uuid PRIMARY KEY,
    kind           text NOT NULL CHECK (kind IN ('ssm-parameter')),
    target_service text NOT NULL,
    key            text NOT NULL,
    previous_value text,
    new_value      text NOT NULL,
    version        bigint CHECK (version IS NULL OR version >= 1),
    changed_at     timestamptz NOT NULL,
    actor          text,
    source         text NOT NULL CHECK (source IN ('RUN_CHANGE_LOG', 'SSM_PARAMETER_HISTORY')),
    -- 원본 위치: `<run_id>/changes.jsonl:<줄>` 또는 `ssm:GetParameterHistory`
    source_ref     text NOT NULL,
    collected_at   timestamptz NOT NULL DEFAULT now()
);

-- 후보 구간 조회 [Incident 시작 − W, Incident 시작]
CREATE INDEX change_event_changed_at_idx ON change_event (changed_at);
-- 같은 변경 조회 (수집 중복 제거)
CREATE INDEX change_event_key_idx ON change_event (kind, key, version);
