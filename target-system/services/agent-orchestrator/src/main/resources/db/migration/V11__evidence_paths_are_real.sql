-- latest_evidence 반환 경로는 실제 렌더링 경로. 부정 문구 생성 금지 (ADR-0061).
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' latest_evidence paths are real and renderable. Do not say they are not real or placeholders.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
