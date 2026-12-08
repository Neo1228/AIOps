# EXP-0079: PostgreSQL 관측 도입

- 날짜: 2026-12-08
- Phase / 작업: DB 관측 고도화
- 대상: PostgreSQL 17, `postgres_exporter`, Grafana, Prometheus
- 관련: ADR-0050

## 원시 데이터

- `infra/postgres/init/02-observability.sql`
- `infra/postgres/slow-queries.sh`
- `infra/grafana/dashboards/postgres.json`
- `infra/prometheus/rules/target-system.yml`
- postgres 로그의 `auto_explain` plan
- Prometheus `/api/v1/rules`, `/api/v1/query`

## 질문

- PostgreSQL 서버 지표가 Prometheus에 수집되는가
- DB별 `pg_stat_statements`가 활성화되는가
- 200ms 초과 쿼리의 실행 계획이 로그에 남는가
- Grafana 대시보드·알림 규칙이 로드되는가
- 상위 쿼리 CLI가 동작하는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d postgres postgres-exporter
docker compose -f infra/compose.yaml restart prometheus grafana
make pg-stat LIMIT=10
curl -s http://127.0.0.1:19187/metrics | grep '^pg_up'
docker exec aiops-postgres-1 psql -U postgres -d chat -c 'SELECT pg_sleep(0.3);'
docker logs --tail 20 aiops-postgres-1
```

기존 볼륨은 `02-observability.sql`이 자동 실행되지 않으므로 `metrics` 계정·extension을 수동 생성한다. 절차는 `infra/postgres/README.md`.

## 결과

| 항목 | 결과 |
| --- | --- |
| `shared_preload_libraries` | `pg_stat_statements,auto_explain` |
| `log_min_duration_statement` | 200ms |
| exporter 상태 | `pg_up=1` |
| Prometheus scrape | `up{job="postgres"}=1` |
| exporter 지표 수 | 630개 |
| `pg_stat_statements` chat | 120행 |
| `pg_stat_statements` orchestrator | 121행 |
| `pg_stat_statements` usage | 122행 |
| 느린 쿼리 | `SELECT pg_sleep(0.25)` 252.428ms |
| auto_explain | plan 로그 기록 |
| Grafana dashboard | `AIOps / PostgreSQL` |
| 알림 규칙 | 10개 (기존 6 + DB 4) |
| `make pg-stat` | 상위 쿼리 출력 |
| `make check` | 통과 |

## 해석

- 애플리케이션 HikariCP 지표와 별도로 DB 서버 연결·DB 크기·tuple·cache hit를 시계열로 확보
- `pg_stat_statements`로 DB별 상위 쿼리 순위 확인
- auto_explain이 200ms 초과 쿼리의 실제 실행 계획을 로그에 남김
- `postgres_exporter`가 Prometheus·Grafana·Alertmanager에 연결
- slow query 원인 분석 시 앱 timeout과 DB 실행 계획을 함께 비교 가능

## 한계

- exporter 기본 지표에 쿼리별 시간 없음, CLI·로그 의존
- `pg_stat_statements` DB별 분리로 단일 뷰 통합 0건
- auto_explain 로그량·디스크 영향 미측정
- 200ms 임계값은 초기 가정
- 다중 인스턴스·replica 0건
- exporter 인증·TLS 0건
- `pg_stat_statements` reset·보존 정책 0건

## 결론

PostgreSQL 서버·쿼리 관측을 추가했다. 앱 지표만으로 불가능했던 DB 내부 상태와 상위 쿼리를 확보했다.

### 지표·알림

- `pg_up` 1
- 연결·DB 크기·cache hit·tuple·lock 지표
- `PostgresDown`, `PostgresConnectionsHigh`, `PostgresCacheHitLow`, `PostgresDatabaseSizeHigh`
- 쿼리별 시간은 CLI 보완
- auto_explain 200ms

### 스모크

- `make pg-smoke`
- `pg_up=1`, `pg_metrics=630`, `prometheus_up=1`
- exporter·Prometheus 교차 확인

### 재현성

| 항목 | 값 |
| --- | --- |
| PostgreSQL | 17.12 |
| exporter | 0.17.1 |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |

### 대시보드 패널

| 패널 | 지표 |
| --- | --- |
| Connections | `pg_stat_database_numbackends` |
| Database size | `pg_database_size_bytes` |
| Tuple activity | `pg_stat_database_tup_*` |
| Cache hit | `blks_hit`·`blks_read` |

### 알림

| 알림 | 조건 |
| --- | --- |
| `PostgresDown` | `pg_up=0` 1분 |
| `PostgresConnectionsHigh` | 80% 초과 5분 |
| `PostgresCacheHitLow` | 99% 미만 10분 |
| `PostgresDatabaseSizeHigh` | 1GB 초과 10분 |

### 기존 볼륨

- init SQL 자동 실행 0건
- metrics 계정·extension 수동
- 재시작 후 설정 확인

### 남은 개선

- 쿼리별 Prometheus 지표
- DB별 통합 뷰
- auto_explain 로그량
- replica·다중 인스턴스
- exporter 인증·TLS

### 결론

DB 서버·쿼리 관측 확보. 앱 지표와 DB 지표 분리. slow query plan 확인 가능.

### 참고

- ADR-0050
- `infra/postgres/README.md`
- `infra/grafana/dashboards/postgres.json`

### 결과 요약

- `pg_up=1`
- 지표 630개
- slow SQL plan
- 대시보드·규칙
- 3 DB extension

### 상태

- 2026-12-08: 도입
- accepted

### 재현성 메모

- Docker Desktop arm64
- 호스트 macOS
- postgres 컨테이너 `aiops-postgres-1`
- exporter `aiops-postgres-exporter-1`

### 확인

- `make pg-smoke`
- `make pg-stat LIMIT=3`
- Grafana dashboard

### 보존

- postgres-data
- Prometheus 7일
