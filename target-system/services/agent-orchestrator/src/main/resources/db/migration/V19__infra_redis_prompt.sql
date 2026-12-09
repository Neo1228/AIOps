-- Redis 인프라 상태 지시 (ADR-0066). exporter preset 사용.
UPDATE agent_definition
SET system_prompt = system_prompt
 || ' Redis 상태는 infra_metrics preset redis_memory_used_bytes, redis_connected_clients,'
 || ' redis_evicted_keys_1h로 조회하고 수치를 인용한다.'
WHERE name = 'assistant-basic';
