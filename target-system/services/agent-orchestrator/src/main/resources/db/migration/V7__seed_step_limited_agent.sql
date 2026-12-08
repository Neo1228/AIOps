-- 단계 제한 실험용 에이전트: max_steps 1로 6단계 초과 경로 재현 (EXP-0043)
INSERT INTO agent_definition (
    agent_id, name, model, system_prompt, allowed_tools, max_steps, max_output_tokens, reserved_tokens)
VALUES (
    '00000000-0000-4000-8000-000000000103',
    'assistant-step-limited',
    'aiops-chat-small',
    'You are a concise assistant. Always call the calculator tool for arithmetic. '
        || 'Answer in the language of the user.',
    ARRAY['calculator'],
    1,
    512,
    4000)
ON CONFLICT (agent_id) DO NOTHING;
