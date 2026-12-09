-- assistant-basic에 인프라 증거 조회 툴 허용 (ADR-0061). 이미지 렌더링은 chat-api UI 담당.
UPDATE agent_definition
SET allowed_tools = allowed_tools || ARRAY['latest_evidence'],
    system_prompt = system_prompt
        || ' When the user asks for infrastructure evidence, call latest_evidence and embed metrics_url and trace_url as Markdown images.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
