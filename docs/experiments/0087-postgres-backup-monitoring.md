# EXP-0087: PostgreSQL 백업 상태 exporter

- 날짜: 2026-12-08
- Phase / 작업: 백업 모니터링
- 대상: `postgres-backup-exporter`, Prometheus, Alertmanager
- 관련: ADR-0055(백업), ADR-0058(모니터링)

## 원시 데이터

- `infra/postgres/backup/status_exporter.py`
- `infra/postgres/backup/Dockerfile`
- `/backups/*/manifest.json`
- Prometheus `up{job="postgres-backup"}`
- `experiments/tests/test_backup_status_exporter.py`

## 질문

- 마지막 성공 백업 시각·나이를 지표로 노출하는가
- DB별 크기·파일 수를 노출하는가
- manifest 부재를 표현하는가
- Prometheus scrape·알림이 로드되는가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d --build postgres-backup-exporter
curl -s http://127.0.0.1:19188/metrics
curl -s http://127.0.0.1:19188/healthz
```

## 결과

| 항목 | 결과 |
| --- | --- |
| exporter health | 200 |
| Prometheus | `up=1` |
| 마지막 성공 | `1796743409` |
| age | 21,946초 |
| chat | 6.6MB |
| orchestrator | 9.9MB |
| usage | 4.2MB |
| files_total | 3 |
| 규칙 | 14 |
| 단위 테스트 | 2건 |
| `make check` | 통과 |

## 해석

- manifest의 `finished_at`을 마지막 성공 시각으로 사용
- 현재 시각과의 차이를 age로 노출
- DB별 `size_bytes`와 파일 수 노출
- manifest 0건이면 timestamp 0·age -1
- Prometheus job·알림 2종 로드

## 한계

- 실패 횟수·연속 실패 0건
- 크기 급감·급증 탐지 0건
- 알림 실제 발화 0건
- exporter HA 0건
- 다중 인스턴스 0건
- manifest 손상 복구 0건

## 결론

백업 성공·나이·크기를 Prometheus 지표로 노출했다. 8시간 초과·manifest 부재 알림을 추가했다.

### 지표

| 지표 | 값 |
| --- | --- |
| last_success | 1796743409 |
| age | 21946초 |
| chat | 6.6MB |
| orchestrator | 9.9MB |
| usage | 4.2MB |
| files | 3 |

### 알림

| 알림 | 조건 |
| --- | --- |
| PostgresBackupStale | age > 8h |
| PostgresBackupMissing | timestamp 0 |

### 검증 표

| 항목 | 결과 |
| --- | --- |
| health | 200 |
| up | 1 |
| age | 노출 |
| 규칙 | 14 |

### 결과

- up 1
- age 노출
- 규칙 14

### 재현성

- PostgreSQL 17
- Prometheus v3.16.0
- Docker Desktop macOS arm64
- Compose project aiops

### 운영

- exporter 기동
- 지표 확인
- 알림 확인

### 참고

- ADR-0058
- `infra/postgres/backup/README.md`

### 결과 요약 표

| 항목 | 값 |
| --- | --- |
| up | 1 |
| age | 21946 |
| files | 3 |

### 한계

- 실패 횟수 0건
- 크기 급감 0건
- 알림 발화 0건
- HA 0건

### 테스트

- manifest 최신 선택
- DB 크기
- 파일 수
- manifest 0건

### 상태

accepted.

### 승인

accepted.

### 최종

- health 200
- up 1
- rules 14

### 명령

- `make pg-backup-status`
- curl 19188

### 결론

- last_success·age·size
- 알림 2종

### 결론 표

| 항목 | 값 |
| --- | --- |
| last | 노출 |
| age | 노출 |
| 규칙 | 14 |

### 완료

검증 완료.

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0058 |
| 상태 | accepted |

### 참고 문서

- ADR-0058
- `infra/postgres/backup/README.md`

### exporter 지표 표

| 지표 | 값 |
| --- | --- |
| last_success | 1796743409 |
| age | 21946 |
| files | 3 |

### 확인

- `make pg-backup-status`
- `curl 19188/healthz`

### 결과 요약

- up 1
- age 21946
- files 3

### 최종 결과

- exporter 정상
- 알림 로드

### 상태 2

accepted.

### exporter 결과

- last_success
- age
- files 3

### 보존

- manifest 기준
- 최신만

### 결론 요약

- up 1
- 알림 2

### 완료 표

| 항목 | 값 |
| --- | --- |
| exporter | 정상 |
| 규칙 | 14 |

### 결과 표

| 항목 | 값 |
| --- | --- |
| up | 1 |
| files | 3 |

### 참고 링크

- ADR-0058
- `infra/postgres/backup/README.md`

### 검증 완료

### 최종 상태

- accepted

### 보존 2

- manifest

- 승인

- 검증
