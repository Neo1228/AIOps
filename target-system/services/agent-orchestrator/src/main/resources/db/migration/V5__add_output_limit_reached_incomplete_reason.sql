-- Agent Run 미완료 사유 추가: OUTPUT_LIMIT_REACHED (최종 응답 finish_reason LENGTH, 잘린 응답 output 기록). 근거: 계약 AgentRunIncompleteReason
ALTER TABLE agent_run DROP CONSTRAINT agent_run_incomplete_reason_ck;

ALTER TABLE agent_run ADD CONSTRAINT agent_run_incomplete_reason_ck CHECK (
    (status = 'INCOMPLETE') = (incomplete_reason IS NOT NULL)
    AND (incomplete_reason IS NULL OR incomplete_reason IN ('MAX_STEPS_EXCEEDED', 'OUTPUT_LIMIT_REACHED')));
