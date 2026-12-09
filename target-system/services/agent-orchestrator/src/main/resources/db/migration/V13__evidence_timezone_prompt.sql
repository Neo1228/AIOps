-- latest_evidence 날짜 범위의 시간대 지시 (ADR-0062). 한국어 사용자 시각은 Asia/Seoul(+09:00).
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' Korean local times are Asia/Seoul (+09:00). Put that offset in ISO-8601 from and to values, for example 2026-12-08T22:00:00+09:00.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
