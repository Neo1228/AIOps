---
id: ADR-0065
title: 에이전트 인프라 수치 조회 - Prometheus preset tool
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- Grafana panel PNG는 추세를 보여주지만 정확한 수치를 텍스트 전달 미지원
- canvas 축 값은 `panel_observation`에서 일부 누락
- 에이전트가 수치를 추측하면 운영 판단 근거 오염
- PostgreSQL·HikariCP·OTel·Loki 값을 한 도구로 조회할 경로 0건

## 측정 근거

| preset | 결과 | 원시 쿼리 |
| --- | --- | --- |
| `http_p95_ms` | llm-gateway 58.50 ms, usage 72.29 ms, tool 137 ms, chat 117 ms, orchestrator 124 ms | Prometheus instant |
| `db_pool_active` | usage-db 0, chat-db 0 | `hikaricp_connections_active` |
| `postgres_connections` | chat 11, usage 11, orchestrator 1, postgres 2 | `pg_stat_activity_count` |
| `otel_export_queue` | 0 items | `otelcol_exporter_queue_size` |
| `loki_dropped_entries_1h` | 0 entries | `loki_write_dropped_entries_total` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| panel PNG만 | 수치 텍스트 부재 |
| canvas OCR | 축·범례 오인, 구현 비용 |
| 수동 PromQL | 에이전트가 쿼리 작성 불가 |
| 하드코딩 값 | 시점 불일치 |

## 요구사항

- 에이전트가 한 번의 툴 호출로 현재 값 조회
- PostgreSQL·HikariCP·OTel·Loki·HTTP preset
- 라벨·값·단위 반환
- Prometheus 장애 은폐 금지
- 새 의존성 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| panel OCR | 기존 이미지 재사용 | 오인·느림 |
| 자유 PromQL | 유연 | 에이전트 쿼리 품질 의존 |
| **preset PromQL** | **검증된 쿼리·작은 출력** | preset 밖 지표 미지원 |
| Grafana API | 패널 값 | 혼합 데이터·인증 |

## 선정 이유

운영 판단에 필요한 핵심 지표를 검증된 PromQL preset으로 고정한다. 에이전트는 preset 이름만 선택하고, 도구는 라벨·값·단위를 구조화해 반환한다. 이미지와 수치를 함께 제공하면 추세는 PNG, 정확한 값은 텍스트로 검증 가능.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | panel PNG만 | 수치 텍스트 부재 |
| 2 | 자유 PromQL | 쿼리 품질 의존 |
| 3 | **preset PromQL tool** | 채택 |
| 4 | Prometheus recording rule·SLO API | preset 증가 시 상향 |

## 결정

- tool-runtime `infra_metrics`: `preset` 하나, 3초 timeout
- preset: `http_p95_ms`, `http_5xx_per_second`, `db_pool_active`, `db_pool_pending`, `db_pool_timeouts_1h`, `postgres_connections`, `postgres_size_bytes`, `postgres_locks`, `otel_export_queue`, `loki_dropped_entries_1h`, `targets_up`
- 반환: `query`, `unit`, `description`, `items[{labels,value}]`
- Prometheus base URL: `http://prometheus:9090`
- assistant-basic V17 허용·프롬프트

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| HTTP p95 | 5개 application 값 |
| PostgreSQL connections | 6개 database 값 |
| HikariCP | ping/active/pending/timeout preset |
| OTel queue | 0 items |
| Loki dropped | 0 entries |
| tool | `COMPLETED` |
| 의존성 | 0건 추가 |

## 재현 조건

```bash
curl -s -X POST http://127.0.0.1:8084/v1/tool-executions \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: metrics-1' \
  -d '{"workspace_id":"00000000-0000-4000-8000-000000000001","run_id":"00000000-0000-4000-8000-000000000215","tool_call_id":"call_metrics_1","tool_name":"infra_metrics","arguments":{"preset":"http_p95_ms"}}'
```

## 트레이드오프

- preset 밖 지표는 조회 불가
- Prometheus 순간값은 장애 구간 평균과 상이 가능
- `items` 최대 20개
- recording rule·SLO 계산 0건

## 남은 한계

- 범위 기반 시계열 집계 preset 0건
- Redis·SQS exporter 미연결
- 자유 PromQL 입력 0건
- panel과 수치의 자동 대조 0건
