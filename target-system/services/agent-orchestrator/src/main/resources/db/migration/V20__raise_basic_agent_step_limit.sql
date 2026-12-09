-- assistant-basic 스텝 한도 상향과 툴 호출 묶음 지시 (ADR-0068, EXP-0092).
-- 다중 항목 요청에서 툴 호출 2건씩 2라운드가 이미 6스텝을 소진 → 10 (측정 근거: EXP-0092)
UPDATE agent_definition
SET max_steps = 10,
    system_prompt = system_prompt
 || ' Batch independent tool calls in one turn, and do not repeat a tool call with the same arguments.'
WHERE name = 'assistant-basic';
