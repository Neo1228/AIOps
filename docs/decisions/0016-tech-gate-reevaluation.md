---
id: ADR-0016
title: 기술 게이트 재평가 — 측정된 미충족·미측정 구분과 스택 유지 (2026-12-01)
status: accepted
tech: []
date: 2026-12-01
phase: P15
supersedes:
---

## 문제

초기 계획의 게이트 기술(Kafka·Redis·검색·그래프 DB·오케스트레이션·관측 저장소·부하·장애 주입·컨테이너·배포)을 도입하지 않은 채 Phase 0~15 운영. 각 기술의 상향 조건이 실제로 측정됐는지, 아니면 측정하지 않아 판단하지 못했는지 구분하고, 지금 도입·교체할 근거가 있는지 판정.

## 기존 방식

| 영역 | 현재 | 근거 |
| --- | --- | --- |
| 이벤트 큐 | SQS(Floci) + PostgreSQL 큐(E1·E2) | ADR-0002, EXP-0011 |
| 검색·반복 판정 | PostgreSQL 전문 검색(같은 문서 Top-1) + 규칙 분류 | EXP-0008, `find_most_similar` |
| 그래프 | PostgreSQL Recursive CTE | ADR-0013 |
| Agent 실행 상태 | PostgreSQL 사가 + lease 재개 | ADR-0008, EXP-0010 |
| Trace 저장 | Collector file exporter + 조회 도구 | ADR-0005 |
| 관측 | Prometheus·Grafana | ADR-0001 |
| 장애 주입 | 대상 시스템 내장 스위치 | ADR-0012 |
| 부하 | 자체 생성기(채팅 1 RPS, 알림 폭증 2,000건/s) | EXP-0011 |
| 통합 테스트 | Docker Compose 스택 | ADR-0004 |
| 배포 | 단일 호스트 Compose | ADR-0001 |

## 측정 근거

| 후보 | 측정 | 결과 | 판정 |
| --- | --- | --- | --- |
| Jaeger(L1)/Tempo(L2) | 부모 링크 누락, trace 1건 재구성, 890MB 속성 검색 | 누락 0, 재구성 5.5초, 검색 23.0초 | 측정된 범위에서 미충족 |
| pgvector / Elasticsearch / Milvus | Incident 검색 Recall@10 (PROJECT.md 95%) | 전문 0.813, 임베딩 0.819, 후보 기준 0.911/0.918 (EXP-0023) | 순위 병목 → 교체 보류(ADR-0017) |
| Kafka / Redis | 알림 폭증 50~2,000건/s 유실·중복·Worker 강제 종료 | 유실 0, 그룹당 분석 1회, 재개 완료 | 측정된 범위에서 미충족 |
| Neo4j | Recursive CTE로 표현 불가한 질의 | 질의 요구 0건(모델·시험 없음) | 미측정(요구 미발생) |
| Temporal | 강제 종료 후 사가 재개·타이머 | lease 만료 → `recover --resume` 완료, 미완료 0 | 측정된 범위에서 미충족 |
| LangGraph·Multi-Agent·LLM SDK | 운영 판단 LLM 필요성 | 운영 파이프라인 LLM 0건(규칙 기반) | 설계상 미도입 |
| Langfuse·DeepEval | 평가 자동화 | 자체 평가기로 판정 JSONL 비교, LLM 0 | 측정된 범위에서 미충족 |
| Testcontainers | 통합 시험 준비·DB 간섭 | Compose로 1초 미만, 간섭 0건, CI 미사용 | 요구 미발생 |
| k6 | 부하 생성 한계 | 자체 생성기 2,000건/s 수신 유지(알림 경로) | 측정된 범위에서 미충족 |
| Toxiproxy·Chaos Mesh | 내장 주입으로 재현 불가한 장애 | 네트워크 수준(패킷 손실·DNS) 미시도 | 미측정 |
| Kubernetes·Argo CD·Terraform·Debezium | 다중 노드·배포 자동화 | 단일 호스트, 요구 0건 | 측정된 범위에서 미충족 |

## 요구사항

- 측정된 미충족은 유지, **미측정**은 "필요 없음"과 구분해 보류(R13).
- 측정 없는 도입·교체 금지. 다만 미측정 항목의 측정 계획 기록.
- 도입 시 `tech:`에 이름을 넣은 새 accepted ADR과 의존성 변경 병기.

## 단계 검토

| 단계 | 후보 (현재·하위·대체) | 검토 시나리오 | 판단 |
| --- | --- | --- | --- |
| 현재 | 파일 trace + 조회 도구(L0), PostgreSQL 검색·큐·사가, Compose | 2026-12-01 측정 | 유지 |
| 대체 후보 | Jaeger(L1)·Tempo(L2) | 누락 링크·재구성 10분·다중 사용자 조회 요구 | 측정된 조건 미충족. 다중 사용자·보존 요구는 미측정 |
| 대체 후보 | pgvector·Elasticsearch·Milvus | 검색 Recall@10 < 95% 또는 False Merge 한계 | 측정 완료. 임베딩이 전문 대비 +0.006으로 교체 근거 부족, 순위 개선 우선(ADR-0017) |
| 상위 후보 | Kafka·Redis | 2,000건/s 초과 또는 다중 소비자 재처리 요구 | 측정된 범위 미충족. 채팅 경로 처리량 상한 미측정 |
| 상위 후보 | Temporal·LangGraph | 사가 재개 불가·타이머 요구 | 측정된 재개 시나리오 성공. 장기 타이머 미측정 |

## 기술 후보

| 후보 | 게이트 | 상향 조건 |
| --- | --- | --- |
| Jaeger / Tempo | `jaeger`, `tempo` | 부모 링크 누락 1건 이상, 재구성 10분 이상, 다중 사용자 조회·보존 요구 측정 |
| pgvector / Elasticsearch / Milvus | `pgvector`, `elasticsearch`, `milvus` | 검색 Recall@10 < 95% (평가셋 측정) |
| Kafka / Redis | `kafka`, `redis` | 2,000건/s 초과 유지·재처리 요구, 채팅 경로 처리량 상한 측정 |
| Neo4j | `neo4j` | Recursive CTE로 표현 불가한 질의 요구 |
| Temporal | `temporal` | 장기 타이머·재개 한계로 복구 불가 |
| LangGraph / Multi-Agent / MCP SDK / LLM SDK | 각 이름 | 운영 판단 LLM 필요성 측정 (현재 0건) |
| Langfuse / DeepEval | 각 이름 | 자체 평가기 한계 측정 |
| Testcontainers | `testcontainers` | CI 복구 또는 Compose 간섭 발생 |
| k6 | `k6` | 자체 생성기 한계(2,000건/s 초과, 채팅 부하 시나리오 표현 한계) |
| Toxiproxy / Chaos Mesh | 각 이름 | 네트워크 수준 장애 재현 요구 |
| Kubernetes / Helm / Argo CD / Terraform / Debezium | 각 이름 | 다중 노드·배포 자동화 요구 |

## 선정 이유

- 측정된 항목은 현재 도구가 요구를 충족했다: trace 누락 0·재구성 5.5초, 큐 유실 0(2,000건/s), 사가 재개 성공.
- 검색 Recall@10은 측정 0건. 이전 초안이 분류 Recall(0.987)을 검색 Recall로 인용한 것은 오류 — 검색은 Top-10 조회와 평가셋을 선행 후 판정.
- 새 기술의 이점이 측정되지 않은 상태에서 컨테이너·의존성을 늘리면 실험 조건이 바뀌어 이전 측정과 비교 곤란.

## 도입 결과

- 변경 0건. 게이트 기술 미도입 유지. `make lint-guardrails`로 게이트 목록과 ADR 정합 확인.

## 트레이드오프

- 파일 trace는 질의당 23초(890MB, 선형 증가)이고 다중 사용자 조회 부재. 보존·동시 조회 요구가 생기면 Jaeger(L1) 상향.
- PostgreSQL 검색은 Top-1 유사 Incident만 제공. Recall@10을 측정하기 전에는 검색 기술 교체 판단 불가.
- Compose 단일 호스트는 노드 장애·수평 확장 미지원. 운영 규모 요구가 생기면 Kubernetes 검토.

## 남은 한계

- **미측정**: trace 다중 사용자·보존 요구, 네트워크 수준 장애 주입, 채팅 경로 처리량 상한, Neo4j 질의 요구, 장기 타이머.
- 검색 Recall@10은 측정 완료(EXP-0023). 순위 개선 후 재측정 필요.
- 측정된 미충족은 현재 데이터 규모(890MB trace, 알림 2,000건/s)와 단일 호스트에 한정.
- 클라우드 관리형 서비스는 Floci 에뮬레이션 범위(SQS·SSM) 밖이라 비교 대상에서 제외.
- 측정 설계의 순환성: 기능이 없어서 필요를 측정하지 못한 항목(검색 Top-10, 네트워크 장애)을 "요구 없음"으로 처리하지 않도록 위 목록에 분리.

## 재현 조건

- Trace: EXP-0022 재현 명령(재구성·`--strict`·890MB 속성 검색), `infra/otel/output/` (git 제외).
- 큐·사가·분류 수치: EXP-0011·EXP-0010·EXP-0008 보고서의 원시 데이터 경로와 재현 명령.
- 검색 Recall@10: EXP-0023(코퍼스 111회·680건, 전문 0.813·임베딩 0.819·후보 기준 0.911/0.918).
