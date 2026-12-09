-- SQS 적체·컨테이너 자원·알림 상태 지시 (ADR-0067). infra_metrics preset 사용.
UPDATE agent_definition
SET system_prompt = system_prompt
 || ' SQS 적체, 컨테이너 CPU·메모리, 알림 상태는 infra_metrics preset sqs_queue_messages,'
 || ' container_memory_mb, container_cpu_percent, alerts_firing, alertmanager_cluster_members로 조회하고 수치를 인용한다.'
WHERE name = 'assistant-basic';
