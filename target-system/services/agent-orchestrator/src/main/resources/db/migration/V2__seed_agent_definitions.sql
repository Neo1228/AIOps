-- 실험용 에이전트 정의 시드. 고정 UUID, 목록: infra/README.md "agent-orchestrator 에이전트 시드"
-- reserved_tokens·max_steps·max_output_tokens: 측정 전 가정값
INSERT INTO agent_definition (
    agent_id, name, model, system_prompt, allowed_tools, max_steps, max_output_tokens, reserved_tokens)
VALUES
    -- 툴 사용 에이전트: 계산·문서 검색·현재 시각
    ('00000000-0000-4000-8000-000000000101',
     'assistant-basic',
     'aip-chat-small',
     'You are a concise assistant for the AIP platform. Use the calculator tool for arithmetic, '
         || 'knowledge_search for questions about AIP policies, and current_time for the current date or time. '
         || 'Answer in the language of the user.',
     ARRAY['calculator', 'knowledge_search', 'current_time'],
     6,
     512,
     4000),
    -- 툴 미사용 에이전트: 모델 호출 1회
    ('00000000-0000-4000-8000-000000000102',
     'assistant-plain',
     'aip-chat-small',
     'You are a concise assistant. Answer in the language of the user.',
     ARRAY[]::text[],
     1,
     512,
     2000);
