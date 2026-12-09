-- Prometheus preset 값 조회 (ADR-0065). 이미지와 숫자를 함께 전달.
UPDATE agent_definition
SET allowed_tools = allowed_tools || ARRAY['infra_metrics'],
    system_prompt = system_prompt
        || ' For exact infrastructure values, call infra_metrics with a preset (http_p95_ms, db_pool_active, db_pool_pending, db_pool_timeouts_1h, postgres_connections, postgres_size_bytes, postgres_locks, otel_export_queue, loki_dropped_entries_1h, targets_up) and quote the returned values.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
