-- runbook 정의(값) 지문: 정의가 바뀌면 이전 검증 이력으로 자율 조치(L3)하지 않도록 조치 시점 정의를 기록 (Phase 12)
ALTER TABLE remediation ADD COLUMN runbook_fingerprint text;

COMMENT ON COLUMN remediation.runbook_fingerprint IS '조치 시점 runbook 정의 SHA-256 (SSM 값·적용 조건·등급 포함)';
