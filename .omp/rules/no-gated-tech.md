---
description: 게이트 기술(AGENTS.md R2)의 의존성·인프라 정의 유입 감지
condition: "(?i)\\b(kafka|redpanda|redis|lettuce|jedis|redisson|valkey|elasticsearch|opensearch|pgvector|milvus|neo4j|langgraph|langchain|autogen|crewai|langfuse|deepeval|jaeger|testcontainers|toxiproxy|kubernetes|kubectl|helm|k3s|chaos-?mesh|temporalio|debezium|schema-registry|terraform|argo-?cd|litellm|spring-ai|modelcontextprotocol|fastmcp)\\b"
scope: "tool:edit(**/*.gradle.kts), tool:write(**/*.gradle.kts), tool:edit(**/pyproject.toml), tool:write(**/pyproject.toml), tool:edit(**/compose*.yaml), tool:write(**/compose*.yaml), tool:edit(**/compose*.yml), tool:write(**/compose*.yml), tool:edit(**/Dockerfile*), tool:write(**/Dockerfile*), tool:edit(infra/**), tool:write(infra/**)"
interruptMode: tool-only
repeatMode: always
---

게이트 기술 감지 (AGENTS.md R2).

- 도입 조건: `docs/decisions/`의 `status: accepted` ADR + `tech` 목록 등재
- ADR 부재 시: 이 변경 중단, `/adr <주제>`로 `proposed` 초안 작성 뒤 사용자 확인
- Phase 0 AWS 서비스는 SQS·SSM Parameter Store만 허용
- 목록 원본: `tools/guardrails/guardrails.py`의 `GATED_TECH`, 검사: `make lint-guardrails`
