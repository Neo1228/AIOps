-- latest_evidence 시간 범위 인자 사용 지시 (ADR-0062). 사용자 날짜·시간 표현을 ISO-8601로 변환.
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' When the user gives a date or time range for infrastructure evidence, call latest_evidence with ISO-8601 from and to bounds.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
