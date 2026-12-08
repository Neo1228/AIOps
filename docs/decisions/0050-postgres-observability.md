---
id: ADR-0050
title: PostgreSQL 관측 - pg_stat_statements·postgres_exporter
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 애플리케이션 지표: HikariCP 풀 상태만, DB 서버 연결·캐시·lock·DB 크기·쿼리별 실행 시간 0건
- S03·S05 DB 계열 장애에서 애플리케이션 timeout만 보이고, SQL별 시간 소비 확인 불가
- `auto_explain`·`pg_stat_statements` 부재로 실행 계획·상위 쿼리 사후 재구성 필요

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| exporter scrape | `pg_up=1`, Prometheus `up{job="postgres"}=1` | `GET :19187/metrics`, Prometheus API |
| exporter 지표 수 | 630개 `pg_*` | `GET :19187/metrics` |
| pg_stat_statements | chat 120·orchestrator 121·usage 122행 | `SELECT count(*)` |
| slow SQL | `SELECT pg_sleep(0.25)` 252.428ms, auto_explain plan 기록 | postgres 로그 |
| 설정 | `shared_preload_libraries=pg_stat_statements,auto_explain`, `log_min_duration_statement=200ms` | `SHOW` |
| 대시보드 | `AIOps / PostgreSQL` 로드 | Grafana API |
| 규칙 | 10개 (기존 6 + DB 4) | Prometheus rules |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| HikariCP 지표 | 앱 풀만, DB 서버 상태·SQL별 시간 부재 |
| `pg_stat_activity` 수동 조회 | 순간 상태만, 이력·상위 쿼리 0건 |
| 슬로우 쿼리 로그만 | 집계·순위·대시보드 0건 |
| APM 쿼리 추적 | 에이전트 의존, DB 내부 통계와 분리 |

## 요구사항

- DB별 연결 수·DB 크기·tuple 활동·cache hit ratio 시계열
- 쿼리별 총 실행 시간 상위 목록
- 200ms 초과 쿼리 실행 계획 로그
- exporter 장애 알림
- 기존 애플리케이션 지표·trace와 독립

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| postgres_exporter | 표준 `pg_*` 지표, Prometheus 호환 | 별도 프로세스, 계정 필요 |
| pgwatch2 | 풍부한 수집 | 구성·저장 부담 |
| pganalyze | SaaS 분석 | 외부 의존 |
| 자체 SQL polling | 통제 | 지표 형식·재시도 직접 구현 |

## 선정 이유

postgres_exporter는 Prometheus 생태계의 표준 exporter이며, 기존 Prometheus·Grafana·Alertmanager에 바로 연결된다. pgwatch2·pganalyze는 현재 규모에 과도하다.

## 결정

- PostgreSQL command에 `shared_preload_libraries=pg_stat_statements,auto_explain`, `log_min_duration_statement=200ms`, `auto_explain.log_min_duration=200ms` 추가
- `metrics` 계정에 `pg_monitor`·DB CONNECT 부여
- `chat`·`orchestrator`·`usage` DB에 `pg_stat_statements` extension
- `postgres-exporter:v0.17.1`, 127.0.0.1:19187
- Prometheus job `postgres`
- Grafana dashboard `aiops-postgres`
- `pg-stat` CLI로 DB별 상위 쿼리 조회
- 규칙 4종: `PostgresDown`, `PostgresConnectionsHigh`, `PostgresCacheHitLow`, `PostgresDatabaseSizeHigh`

```mermaid
flowchart LR
  P[(PostgreSQL 17)] --> E[postgres_exporter 9187]
  E --> M[Prometheus]
  M --> G[Grafana<br/>aiops-postgres]
  M --> A[Alertmanager]
  P --> L[postgres logs<br/>auto_explain]
  C[pg-stat CLI] --> P
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | HikariCP 지표 | 앱 풀만, DB 내부 0건 |
| 하위 | L1 | pg_stat_activity 수동 | 순간 상태만 |
| 대체 | L2 | 슬로우 쿼리 로그 | 원문만, 집계·순위 부재 |
| 채택 | L3 | postgres_exporter + pg_stat_statements | 표준 지표·상위 쿼리 |
| 상위 | L4 | pgwatch2·pganalyze | 현재 규모에 과도 |

상향 조건: 다중 인스턴스·장기 쿼리 이력·SaaS 분석이 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| exporter | `pg_up=1` |
| Prometheus | `up{job="postgres"}=1` |
| 지표 | 630개 |
| pg_stat_statements | 3 DB 활성 |
| slow SQL | 252.428ms, plan 기록 |
| dashboard | 로드 |
| 규칙 | 10개 |

## 트레이드오프

- PostgreSQL 재시작 필요 (`shared_preload_libraries`)
- `auto_explain`은 200ms 초과 쿼리마다 plan 로그, 로그량 증가
- exporter 계정·비밀번호 추가
- `pg_stat_statements`는 DB별로 분리, 단일 exporter로 전체 쿼리 통합 불가
- exporter 장애 시 DB 지표 공백

## 남은 한계

- 쿼리별 메트릭은 exporter 기본 지표에 없음, CLI·로그 의존
- `pg_stat_statements` reset·보존 정책 0건
- auto_explain 로그량·디스크 영향 미측정
- 다중 인스턴스·replica 0건
- exporter 인증·TLS 0건
- slow query 임계값 200ms는 초기 가정

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d postgres postgres-exporter
make pg-stat LIMIT=10
curl -s http://127.0.0.1:19187/metrics | grep '^pg_up'
docker exec aiops-postgres-1 psql -U postgres -d chat -c 'SELECT pg_sleep(0.3);'
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 지표·알림 설계

- `pg_up`은 exporter→Postgres 연결 상태
- 연결 비율은 `sum(pg_stat_database_numbackends)/max(pg_settings_max_connections)`
- cache hit는 `blks_hit/(blks_hit+blks_read)` 5분 rate
- DB 크기는 `pg_database_size_bytes` 1GB 임계
- 쿼리별 시간은 exporter 기본 지표에 없어 `pg-stat` CLI로 보완
- auto_explain은 200ms 초과 쿼리 plan을 로그에 기록

## 스모크

- `make pg-smoke`: `pg_up=1`, `pg_metrics=630`, `prometheus_up=1`
- exporter `/metrics` 직접 조회
- Prometheus `up{job="postgres"}` 교차 확인
- 실패 시 종료 코드 1

## 재현성

| 항목 | 값 |
| --- | --- |
| PostgreSQL | 17.12 |
| exporter | 0.17.1 |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |

## 대시보드 패널

| 패널 | 지표 |
| --- | --- |
| Connections | `pg_stat_database_numbackends` |
| Database size | `pg_database_size_bytes` |
| Tuple activity | `pg_stat_database_tup_*` |
| Cache hit | `blks_hit`·`blks_read` |

## 기존 볼륨 마이그레이션

- init SQL은 새 볼륨에서만 실행
- 기존 볼륨은 metrics 계정·extension 수동 생성
- 재시작 후 `SHOW shared_preload_libraries` 확인
- exporter 재기동 후 `pg_up=1` 확인

## 후속 작업

- 쿼리별 exporter 지표·통합 뷰
- auto_explain 로그량·회전
- replica·다중 인스턴스
- exporter 인증·TLS
- slow query 임계값 조정

## 결론 요약

DB 서버·쿼리 관측 확보. 앱 지표와 DB 지표 분리. slow query plan 확인 가능.

## 참고

- `infra/postgres/README.md`
- `docs/experiments/0079-postgres-observability.md`
- `infra/grafana/dashboards/postgres.json`

## 결과 요약

- `pg_up=1`
- 지표 630개
- slow SQL plan
- 대시보드·규칙
- 3 DB extension

## 상태

- 2026-12-08: 도입
- accepted

## 재현성 메모

- Docker Desktop arm64
- postgres `aiops-postgres-1`
- exporter `aiops-postgres-exporter-1`

## 확인

- `make pg-smoke`
- `make pg-stat LIMIT=3`
- Grafana dashboard

## 보존

- postgres-data
- Prometheus 7일
