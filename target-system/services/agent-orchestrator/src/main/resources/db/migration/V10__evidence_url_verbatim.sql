-- latest_evidence 결과 URL을 그대로 사용하도록 지시 (ADR-0061). 호스트·경로 창작 금지.
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' For latest_evidence, use the returned metrics_url and trace_url paths verbatim. Never invent image hosts or paths.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
