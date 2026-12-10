# PostgreSQL

대상 시스템 DB와 관측 설정. 근거: ADR-0050.

## 구성

| 항목 | 값 |
| --- | --- |
| 이미지 | `postgres:17` |
| 포트 | 127.0.0.1:5432 |
| DB | chat, orchestrator, usage |
| 볼륨 | `postgres-data` |
| exporter | `prometheuscommunity/postgres-exporter:v0.17.1` |
| exporter 포트 | 127.0.0.1:19187 |

## 관측 설정

| 설정 | 값 |
| --- | --- |
| `shared_preload_libraries` | `pg_stat_statements,auto_explain` |
| `pg_stat_statements.track` | all |
| `pg_stat_statements.max` | 10000 |
| `log_min_duration_statement` | 200ms |
| `auto_explain.log_min_duration` | 200ms |
| `auto_explain.log_analyze` | on |

## 계정·extension

`02-observability.sql`:

- `metrics` 계정, `pg_monitor`
- chat·orchestrator·usage CONNECT
- 각 DB `pg_stat_statements` extension

기존 볼륨은 init SQL이 재실행되지 않는다. 아래 수동 적용:

```bash
docker exec aiops-postgres-1 psql -U postgres -d postgres \
  -c "CREATE USER metrics WITH PASSWORD 'metrics';" \
  -c "GRANT pg_monitor TO metrics;" \
  -c "GRANT CONNECT ON DATABASE chat TO metrics;" \
  -c "GRANT CONNECT ON DATABASE orchestrator TO metrics;" \
  -c "GRANT CONNECT ON DATABASE usage TO metrics;"
for db in chat orchestrator usage; do
  docker exec aiops-postgres-1 psql -U postgres -d "$db" \
    -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
done
```

## 지표

| 지표 | 의미 |
| --- | --- |
| `pg_up` | exporter 연결 |
| `pg_stat_database_numbackends` | DB별 연결 수 |
| `pg_database_size_bytes` | DB 크기 |
| `pg_stat_database_blks_hit`·`blks_read` | cache hit |
| `pg_stat_database_tup_*` | tuple 활동 |
| `pg_locks_count` | lock 수 |
| `pg_settings_max_connections` | 최대 연결 |

## 대시보드·알림

- Grafana `AIOps / PostgreSQL` (`uid: aiops-postgres`)
- 규칙: `PostgresDown`, `PostgresConnectionsHigh`, `PostgresCacheHitLow`, `PostgresDatabaseSizeHigh`
- Prometheus job `postgres`

## 상위 쿼리

```bash
make pg-stat LIMIT=10
```

DB별 `pg_stat_statements` 상위 `total_exec_time`을 출력한다.

## 검증

```bash
curl -s http://127.0.0.1:19187/metrics | grep '^pg_up'
docker exec aiops-postgres-1 psql -U postgres -tAc 'SHOW shared_preload_libraries;'
docker exec aiops-postgres-1 psql -U postgres -d chat -c 'SELECT pg_sleep(0.3);'
docker logs --tail 20 aiops-postgres-1
```

## 한계

- 쿼리별 시간은 exporter 기본 지표 0건
- DB별 `pg_stat_statements` 통합 뷰 0건
- auto_explain 로그량 미측정
- 다중 인스턴스·replica 0건
- exporter 인증·TLS 0건
- 200ms 임계값 초기 가정

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 최초 기동 | 새 볼륨이면 init SQL 자동 |
| 기존 볼륨 | metrics 계정·extension 수동 |
| exporter 장애 | `docker compose logs postgres-exporter` |
| DB 재시작 | `shared_preload_libraries` 적용 확인 |
| 쿼리 통계 초기화 | `pg_stat_statements_reset()` |
| 느린 쿼리 | `make pg-stat`, postgres 로그 |
| 대시보드 | Grafana `AIOps / PostgreSQL` |
| 알림 | Prometheus rules, Alertmanager |

## 설정 검증

```bash
docker exec aiops-postgres-1 psql -U postgres -tAc 'SHOW shared_preload_libraries;'
docker exec aiops-postgres-1 psql -U postgres -tAc 'SHOW log_min_duration_statement;'
curl -s http://127.0.0.1:19187/metrics | grep '^pg_up'
```

## 보안

- exporter 계정은 `pg_monitor`·CONNECT만
- DB 비밀번호는 로컬 고정값
- exporter 19187은 127.0.0.1 바인딩
- auto_explain 로그에 SQL 전문 포함 가능성
- 외부 노출 시 TLS·비밀 관리 필요

## 스모크

```bash
make pg-smoke
# {"ok": true, "pg_up": 1, "pg_metrics": 630, "prometheus_up": 1}
```

exporter·Prometheus 중 하나라도 실패하면 종료 코드 1.

## 대시보드 패널

| 패널 | 쿼리 |
| --- | --- |
| Connections | `pg_stat_database_numbackends` |
| Database size | `pg_database_size_bytes` |
| Tuple activity | tup insert·update·delete rate |
| Cache hit | blks hit / (hit + read) |

## 알림 규칙

| 알림 | 조건 |
| --- | --- |
| `PostgresDown` | `pg_up == 0` 1분 |
| `PostgresConnectionsHigh` | 연결 80% 초과 5분 |
| `PostgresCacheHitLow` | cache hit 99% 미만 10분 |
| `PostgresDatabaseSizeHigh` | DB 1GB 초과 10분 |

## 재현성

| 항목 | 값 |
| --- | --- |
| PostgreSQL | 17.12 |
| exporter | 0.17.1 |
| Prometheus | v3.16.0 |
| Grafana | 13.3.2 |

## 기존 볼륨 마이그레이션 순서

1. `postgres` 재생성 전 데이터 백업 확인
2. `docker compose up -d postgres`로 command 적용
3. `shared_preload_libraries` 확인
4. `metrics` 계정·CONNECT 생성
5. 3개 DB extension 생성
6. exporter 재기동, `pg_up=1` 확인
7. Prometheus target 확인

## 후속

- 쿼리별 지표
- 통합 뷰
- 로그량
- replica
- 인증·TLS

## 결론

DB 서버·쿼리 관측 확보.

## 참고

- ADR-0050
- EXP-0079

## 결과

- `pg_up=1`
- 지표 630개
- slow SQL plan 기록
- 대시보드·규칙 로드
- 3 DB extension 활성

## 상태

- 2026-12-08: 도입
- accepted ADR-0050

## 재현성 메모

- Docker Desktop arm64
- postgres 컨테이너 `aiops-postgres-1`
- exporter 컨테이너 `aiops-postgres-exporter-1`

## 확인

- `make pg-smoke`
- `make pg-stat LIMIT=3`

## 보존

- postgres-data 볼륨
- exporter 통계는 Prometheus 7일

- PostgreSQL 17.12

## 논리 백업

| 항목 | 값 |
| --- | --- |
| 서비스 | `postgres-backup`, `intelligence-db-backup` |
| 주기 | 6시간 |
| 방식 | `pg_dump -Fc`, DB별 dump |
| 대상 | PostgreSQL: chat·orchestrator·usage; intelligence-db: 전체 실험·운영 스키마 |
| 보관 | 자동 삭제 중단; 기존 백업 삭제는 사용자 승인 뒤 수동 수행 |
| 위치 | 호스트 디렉터리 `${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}` (Docker 볼륨·VM 디스크 외부) |
| manifest | DB 집합별 `sha256`·크기·시각 |
| 복원 검증 | 최신 dump → 임시 DB, table·행 수 비교 |
| 실행 | `make backup-now`, `make backup-restore-check STRICT=1` |

백업은 실행 중 DB에 논리 덤프를 만든다. PostgreSQL 재시작은 없다.

## 백업 절차

```bash
make backup-now
make backup-restore-check STRICT=1
```

## 복원 검증

- 최신 timestamp 디렉터리 선택
- `chat.dump`를 `restore_check_<epoch>` DB에 복원
- 원본·복원 table 수 비교
- 검증 후 임시 DB 삭제
- 실패 시 종료 코드 1

## 백업 한계

- RPO 최대 6시간
- 오프사이트·암호화 0건
- intelligence DB 제외
- 행 수·제약조건 전수 비교 0건
- 백업 실패 알림 0건
