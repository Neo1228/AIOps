-- Tempo trace 요약 지시 (ADR-0063 개정). 실제 span 수·서비스 수·duration 인용.
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' When capture_evidence returns trace_observation, include the span count, service count, and duration from that value.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
