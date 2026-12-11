---
id: ADR-0086
title: 알림 수신 경로(E2)의 한계 실측과 브로커 도입 트리거 (PostgreSQL 유지, 마이크로배치 선행, Redis·Redpanda 보류)
status: proposed
tech: [kafka, redis]
date: 2026-12-12
phase: Phase 17
supersedes:
---

## 문제

- EXP-0011은 알림 수신 PostgreSQL 큐(E2)를 2,000건/s·1.4 s 폭증까지만 측정(조용한 호스트, 합성에 가까운 재생)했고 Kafka·Redis 재검토 조건을 수치로 남겼으나, 실제 도착 간격 구조(군집·일주기)와 실제 호출 의존 형태에서의 천장, 안정성(강제 종료·비대), 독립 소비자 확장은 미측정
- 사용자 제안 기술(Kafka, Redis Streams, Debezium·Outbox, Schema Registry, Temporal)이 구조적으로 이기는 시나리오와 손익분기의 문서화 0건
- R2: `kafka`·`redis`는 `GATED_TECH`. 이 ADR은 `proposed`이며 Compose·서비스 코드·`infra/inventory.toml` 변경 0건

## 기존 방식

| 항목 | 현황 | 근거 |
| --- | --- | --- |
| 수신 | `Watch._emit` 한 트랜잭션: Event·근거 INSERT + `QueuedIngest` → `PostgresAlertRepository.enqueue`(알림 `ON CONFLICT DO NOTHING` + 그룹 작업 UPSERT). 알림당 트랜잭션 1개 | `intelligence/src/incident_intelligence/monitoring/application/watch.py`, `alert_processing/adapters/postgres_alert_repository.py` |
| 분석 | `alerts work` Worker, `FOR UPDATE SKIP LOCKED`·lease 5 s·시도 상한 3·DLQ | `work_queue.py`, V0009 |
| 수요 | 실제 수신 알림 수는 1건/s 미만(감지 주기 15 s 단위 이상 신호), PROJECT.md §10.4 피크 가정 200건/s | EXP-0011, EXP-0113 |

## 측정 근거

원시: `docs/evidence/2026-12-12/alert-storm/`. 보고서: EXP-0113. 데이터: Azure Functions Invocation Trace 2021(도착 시각, CC-BY), Alibaba cluster-trace-microservices-v2022 `CallGraph_0`(호출 의존 형태). **호스트 혼잡(load average 25~53)에서 측정한 값이라 절대값이 아닌 같은 조건 상대 비교와 경계 위치가 근거**이며 모든 값은 반복 1회.

| 측정 | 결과 |
| --- | --- |
| PG 단일 트랜잭션 수신 천장(pgbench, 4 vCPU) | 제안 200/s 달성 196.8(스케줄 지연 평균 21.8 ms), 1,000/s 달성 627.8(스케줄 지연 평균 5.6 s), 제한 없음 942.7(CPU 최대 378 %). 처음 실패하는 요구는 수신 지연 |
| PG 마이크로배치(100건/트랜잭션, 제안 변형) | 제안 1,000/s 달성 969(지연 평균 2.6 ms), 5,000·20,000/s 제안에서 달성 2,033·2,069. 천장은 CPU 포화 전(최대 165 %) 그룹 작업 핫 행 잠금(대기 31). 제한 없음은 960/s로 오히려 하락 |
| 비대 | job 테이블 120 행이 vacuum 전 3.4~3.6 MiB, 죽은 튜플 최대 26,404, 수동 VACUUM 1.0~6.2 s |
| 정확성(전 실행) | 유실 0, 그룹 수 = 독립 산술 기대값, 그룹당 전체 분석 1회, 중복 판정 0, 10 % 재전송 전부 `DUPLICATE` |
| 강제 종료 | Worker 종료: 유실 0·중복 0. Redpanda 소비자 종료: 유실 0·중복 0, 재기동 후 약 7 s에 적체 0 |
| 독립 소비자 3개가 100만 건 전부 읽기 | PG 46.5 s(단독 17.0 s의 2.7배), Redis 72.3 s, Redpanda 20.2 s |
| 처음부터 재생(100만 건) | PG 8.7 s, Redpanda 12.2 s, Redis 55.9 s |
| 브로커 앞 수신 | Redpanda 1,026/s·Redis 638/s 수용(클라이언트 한계, 천장 미도달). 종단은 PG 배치 적재가 천장 |

## 요구사항

| 요구 | 기준 | 근거 |
| --- | --- | --- |
| 수신 지연 | 수신 스케줄 지연 p95 100 ms 이하 | EXP-0011 재검토 조건 |
| 유실·중복 | 유실 0, 그룹당 전체 분석 1회 | PROJECT.md §10.3, EXP-0113 |
| 복구 | Worker·소비자 강제 종료 뒤 유실 0, 중복 분석 0 | EXP-0011, EXP-0113 |
| 독립 소비 | 같은 이력을 읽는 소비자 증가 시 서로 영향 최소 | PROJECT.md §10.2 |
| 게이트 | `kafka`·`redis` accepted ADR 필수(R2), 단계적 도입(R13) | `tools/guardrails/guardrails.py` |

## 단계 검토

| 단계 | 기술 | 검토 결과 | 상향 조건 |
| --- | --- | --- | --- |
| L1 **현재** | PostgreSQL 작업 테이블(알림당 트랜잭션) | 유지. 현재 수요 1건/s 미만, §10.4 평균 200/s에서 스케줄 지연 평균 21.8 ms. 천장 0.63~0.94k/s | 아래 `재검토 조건` |
| 하위: PG 마이크로배치 | 같은 테이블, 100건/트랜잭션 | **다음 단계(기존 기술)**. 천장 약 2.0~2.1k/s로 단일 트랜잭션의 약 2.2배, 컨테이너 +0. 코드 변경 1곳(수신 SQL)이며 현행 코드 변경은 이 ADR 범위 밖 | 마이크로배치 천장의 60 %(약 1,200/s) 지속 또는 핫 행 대기 지속 |
| 대체: Redis Streams 수신 버퍼 | 소비자 그룹 | 보류. 수신 지연 분리는 Redpanda와 같고 메모리 7 MiB로 가장 작으나 100만 건 독립 소비자 3개 72.3 s·재생 55.9 s로 PG보다 느림(이 하네스). 종단 천장은 PG 배치 적재 | 수신 지연 분리가 필요하고 독립 소비자가 1개일 때 후보 |
| L3 상위: Redpanda(Kafka API) 수신 버퍼 | 로그 브로커·소비자 그룹 | 보류. 이긴 구간은 하나: 같은 이력을 전부 읽는 독립 소비자 3개(20.2 s 대 PG 46.5 s). 재생은 PG가 더 빠름(8.7 s 대 12.2 s). 비용: 컨테이너 +1, 메모리 164~265 MiB, MSK 3대 월 약 $455.33(AWS 페이지 예시 인용, 가정) | 아래 `재검토 조건` |
| 미측정 | Debezium, Schema Registry, Temporal | 측정 0건. 브로커 채택 전에는 CDC 도착지 없음, 계약은 JSON Schema로 충족, 내구 실행은 lease·DLQ로 충족(EXP-0113 `도입 서류`) | 해당 기술의 손익분기 조건(EXP-0113) |

## 기술 후보

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |
| 현상 유지 + 트리거 설정 (선택) | 컨테이너 0, 검증된 경로 | 천장 0.6k/s 초과 시 지연 증가 | 위 표 |
| PG 마이크로배치(다음 단계) | 컨테이너 0, 천장 2.2배 | 핫 행 잠금이 새 천장, 코드 변경 | 천장 2.0~2.1k/s, 전체 경로(Worker 분석) 미측정 |
| Redpanda 버퍼 | 독립 소비자 3개 확장, 수신 분리 | 컨테이너 +1, 운영 복잡도, DLQ 재구현 | 독립 소비자 3개 20.2 s, 수신 1,026/s(클라이언트 한계) |
| Redis Streams 버퍼 | 메모리 최소, 수신 분리 | 소비자 3개·재생에서 열세, 공유 장애 반경, 네이티브 DLQ 부재 | 수신 638/s(클라이언트 한계), 재생 55.9 s |

## 선정 이유

1. 처음 실패하는 요구는 수신 지연이며 PG 마이크로배치라는 기존 기술로 약 2.2배 확장 가능, R13의 낮은 단계 잔존
2. 브로커가 측정에서 이긴 구간은 "같은 전체 이력을 읽는 독립 소비자 3개 이상" 하나이고 현재 독립 소비자는 1개. 재생은 PG 보존 테이블이 더 빠름
3. 브로커 앞에 두어도 종단 천장은 PG 배치 적재(약 2k/s)라서 수신 속도 단독 근거로는 이득 0
4. 따라서 도입 기각이 아닌 **보류 + 수치 트리거**. 실험 한계(호스트 혼잡, 클라이언트 한계, 1회 반복) 때문에 trigger 값은 재측정으로 확정

## 도입 결과

- 서비스 코드·계약·Compose·`infra/inventory.toml` 변경 0건(평가 전용)
- 산출물: `experiments/tools/scale_alertstorm_*`(데이터 가공, 재생 하네스, pgbench, 소비자 시험, 요약, 실행 행렬), EXP-0113, 원시 데이터 `docs/evidence/2026-12-12/alert-storm/`
- 측정 객체 정리: `nrv-alertstorm-*`·`nrv-consumers-*` 컨테이너(`--rm`), 임시 DB `scale_*` 삭제

## 트레이드오프

- 보류의 비용: 독립 소비자 3개가 필요해지는 시점에 도입 작업(계약 신설, 이중 발행, 전환)이 그때 발생. 트리거를 수치로 두어 판단 지연 최소화
- 마이크로배치의 비용: 알림 단위 지연의 배치 크기만큼 증가 가능(미측정) 핫 행 잠금이 새 천장
- 측정 한계: 아래 `남은 한계`

## 남은 한계

- 호스트 혼잡(load average 25~53)·클라이언트 한계·반복 1회. pgbench가 DB 컨테이너 cgroup을 공유
- 지속 10분 이상 실행, 일주기 압축, 10배 스파이크 시나리오는 하네스 구현만 하고 **미실행**
- Redis·Redpanda의 진짜 수신 천장, 배치 중간 강제 종료의 재전달, Redis 소비자 강제 종료 수신 실행, Debezium·Schema Registry·Temporal, SQS·ElastiCache 요금은 미측정·미확인
- 정답(장애 경계)은 합성 정의. 수신 그룹화가 서비스 지문 단위라 정답 장애 대비 Incident 수가 4.3~4.7배(서비스 간 상관은 후속 단계)
- 발견: a2 정규화가 숫자만 다른 서비스명을 한 지문으로 합침(`MS_58845`·`MS_51234` → `MS_5<num>`). 별도 수정 필요 시 후속 항목

### 재검토 조건 (트리거)

| 트리거 | 기준 | 현재 값 | 다음 단계 |
| --- | --- | --- | --- |
| 수신 지연 | 지속 수신 제안 속도 > 약 400/s 또는 수신 스케줄 지연 p95 > 100 ms (단일 트랜잭션 천장 628의 약 60 %) | 현재 <1/s, 가정 §10.4 평균 200/s | PG 마이크로배치 |
| 마이크로배치 포화 | 지속 > 약 1,200/s(배치 천장의 60 %) 또는 그룹 작업 행 Lock 대기 지속 | 미해당 | 수신 프로세스 축소·핫 행 분할을 먼저 측정, 그다음 Redpanda 수신 버퍼 |
| 독립 소비자 | 같은 이력을 전부 읽는 독립 소비자 ≥ 3 | 1 | Redpanda(100만 건 3개 20.2 s 대 PG 46.5 s). 2개일 때는 PG 보존 테이블 커서 우선 |
| 재생 | 새 알고리즘 재생이 SQL 보존 테이블로 불가 | 0건(100만 건 8.7 s) | 보존 테이블 우선 |
| 비대 | job 테이블 크기 > 100 MiB 또는 vacuum 지연으로 수신 지연 악화 | 3.6 MiB(120 행) | 파티셔닝·autovacuum 조정 우선 |

위 중 하나가 관측되면 같은 하네스로 해당 조건을 재측정(조용한 호스트에서 반복 3회 이상)한 뒤 이 ADR을 갱신하거나 후속 ADR을 작성한다.

## 재현 조건

- 환경: macOS arm64, Colima VM 10 CPU·약 12.6 GiB, `pgvector/pgvector:pg17`, `redis:7.4-alpine`, `docker.redpanda.com/redpandadata/redpanda:v25.2.10`, Python 3.13(uv), 호스트 load average 25~53

```bash
bash experiments/tools/scale_alertstorm_pgbench.sh docs/evidence/2026-12-12/alert-storm/pgbench 200 1000 5000 20000 0
bash experiments/tools/scale_alertstorm_matrix.sh ladder
bash experiments/tools/scale_alertstorm_matrix.sh broker2 docs/evidence/2026-12-12/alert-storm
python3 experiments/tools/scale_alertstorm_summarize.py docs/evidence/2026-12-12/alert-storm
docker ps -a --filter name=nrv-alertstorm --filter name=nrv-consumers   # 0건
```

- 근거 문서: [AWS MSK 요금](https://aws.amazon.com/msk/pricing/)(확인일 2026-12-11, 페이지 예시 값 인용), [Azure Functions Invocation Trace 2021](https://github.com/Azure/AzurePublicDataset/blob/master/AzureFunctionsInvocationTrace2021.md), [Alibaba cluster-trace-microservices-v2022](https://github.com/alibaba/clusterdata/tree/master/cluster-trace-microservices-v2022)
