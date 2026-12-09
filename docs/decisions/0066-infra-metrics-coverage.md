---
id: ADR-0066
title: 인프라 지표 수집 범위 - Loki·Tempo·Alertmanager·Grafana·Redis
status: accepted
tech: []
date: 2026-12-09
phase: Phase 16
supersedes:
---

## 문제

- Prometheus scrape 대상이 서비스·PostgreSQL·OTel·Alloy에 한정
- Loki·Tempo·Alertmanager·Grafana·Redis는 실행 중이지만 Prometheus target 0건
- `targets_up`·`infra_metrics`의 Redis 상태 조회 0건

## 측정 근거

| 항목 | 결과 |
| --- | --- |
| 기존 target | 10개, Redis·Loki·Tempo·Alertmanager·Grafana 0건 |
| Loki `/metrics` | 200 |
| Tempo `/metrics` | 200 |
| Grafana `/metrics` | 200 |
| Alertmanager | 내부 9093 `/metrics` |
| Redis exporter image | `sha256:120f7ec...` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 서비스 Actuator만 | 인프라 자체 상태 미수집 |
| Alloy scrape | Redis 지표 미제공 |
| 수동 docker inspect | 시계열·알림 불가 |

## 요구사항

- Loki·Tempo·Alertmanager·Grafana scrape
- Redis 지표 exporter
- `targets_up`에 포함
- Redis memory·client·eviction preset
- 기존 대상 영향 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| Docker API exporter | 컨테이너 상태 | 앱 지표 아님 |
| 각 `/metrics` scrape | 표준 | Redis 미제공 |
| **Redis exporter + 각 `/metrics`** | **표준 지표** | 컨테이너 1개 추가 |
| 자체 health API | 단순 | 시계열 미제공 |

## 선정 이유

Loki·Tempo·Alertmanager·Grafana는 이미 Prometheus 형식 `/metrics`를 제공한다. Redis만 공식 exporter가 필요하므로 `oliver006/redis_exporter`를 추가한다. 5개 target을 같은 Prometheus에 붙이면 기존 알림·Grafana와 동일 경로로 상태를 조회한다.

## 단계 검토

| 단계 | 방식 (하위·대체 포함) | 판정 |
| --- | --- | --- |
| 1 | 기존 서비스 Actuator만 | 인프라 상태 미수집 |
| 2 | 각 `/metrics` scrape | Redis 미지원 |
| 3 | **Redis exporter + `/metrics` scrape** | 채택 |
| 4 | Docker API·cAdvisor | 컨테이너 자원 상세 필요 시 상향 |

## 결정

- Prometheus job: `loki`, `tempo`, `alertmanager`, `grafana`, `redis`
- `redis-exporter` `v1.67.0`, 127.0.0.1:19121
- `infra_metrics` preset: `redis_memory_used_bytes`, `redis_connected_clients`, `redis_evicted_keys_1h`
- 인벤토리 `infra/inventory.toml` 등재

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| Prometheus target | +5 |
| Redis preset | memory·clients·evictions |
| 기존 target | 영향 0건 |
| host port | 19121 |

## 재현 조건

```bash
docker compose -p aiops -f infra/compose.yaml up -d redis-exporter
curl -s http://127.0.0.1:19090/api/v1/targets | jq -r '.data.activeTargets[] | [.labels.job,.health] | @tsv'
```

## 트레이드오프

- redis-exporter 컨테이너 1개
- Prometheus target·series 증가
- Redis exporter 자체 healthcheck 0건

## 남은 한계

- SQS 지표: ADR-0067에서 해소 (usage-service gauge `aiops_sqs_queue_messages`)
- cAdvisor 컨테이너 자원 지표: ADR-0067에서 해소 (Alloy 내장 cAdvisor, Prometheus job `cadvisor`)
- Alertmanager 알림 상태 preset: ADR-0067에서 해소 (`alerts_firing`, `alertmanager_alerts_by_state`, `alertmanager_cluster_members`)
- Grafana dashboard 신규 panel: ADR-0067에서 해소 (`aiops-target-system` panel 24~29)
