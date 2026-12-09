-- 인시던트 설명과 증거 캡처 답변이 512 토큰에서 잘림 (EXP-0100). 출력 한도 512 → 1024
UPDATE agent_definition SET max_output_tokens = 1024 WHERE name = 'assistant-basic';
