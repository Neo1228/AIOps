-- assistant-basic에 증거 캡처 툴 허용 (ADR-0063). 캡처 후 반환 URL을 그대로 사용.
UPDATE agent_definition
SET allowed_tools = allowed_tools || ARRAY['capture_evidence'],
    system_prompt = system_prompt
        || ' When the user asks to capture infrastructure evidence, call capture_evidence with trace_id, from, to, and interval. Use the returned metrics_url and trace_url verbatim.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
