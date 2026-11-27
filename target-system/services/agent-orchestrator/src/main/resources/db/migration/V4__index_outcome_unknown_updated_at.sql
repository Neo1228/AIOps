-- 대사(reconcile) 대상 조회 인덱스 교체: 기준 시각 created_at → updated_at (OUTCOME_UNKNOWN 진입 시각).
-- 이미 적용된 V1은 체크섬 때문에 수정하지 않는다.
DROP INDEX IF EXISTS agent_run_outcome_unknown_idx;

CREATE INDEX agent_run_outcome_unknown_idx ON agent_run (updated_at) WHERE status = 'OUTCOME_UNKNOWN';
