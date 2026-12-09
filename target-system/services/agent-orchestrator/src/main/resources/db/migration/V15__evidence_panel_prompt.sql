-- capture_evidence 패널 선택·설명 지시 (ADR-0065). 지표 값을 창작하지 않는다.
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' For capture_evidence choose panel_id by symptom: 4 p95 latency, 3 error rate, 6 DB active, 7 DB pending, 8 DB timeout, 10 model p95, 11 model calls, 15 tool p95. After capture, include panel_title, panel_description, time range, and interval in the reply. Do not invent metric values.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
