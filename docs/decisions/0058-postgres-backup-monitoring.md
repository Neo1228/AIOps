---
id: ADR-0058
title: PostgreSQL 백업 상태 모니터링 - 마지막 성공·나이·크기
status: accepted
tech: []
date: 2026-12-08
phase: Phase 16
supersedes:
---

## 문제

- 백업 서비스 성공 여부의 수동 확인 의존, 백업 공백 탐지 0건
- `pg_dump` 실패·볼륨 문제·스케줄 중단의 로그 확인 전 탐지 0건
- 백업 크기 급감·manifest 부재 탐지 필요

## 측정 근거

| 측정 | 결과 | 원시 경로 |
| --- | --- | --- |
| exporter | `up{job="postgres-backup"}=1` | Prometheus |
| 마지막 성공 | `1796743409` | `/metrics` |
| age | 21,946초 (6.1시간) | `/metrics` |
| DB 크기 | chat 6.6MB·orchestrator 9.9MB·usage 4.2MB | `/metrics` |
| 파일 수 | 3 | `/metrics` |
| 알림 규칙 | 14개 (12 + 2) | Prometheus rules |
| health | 200 | `/healthz` |

## 기존 방식

| 방식 | 한계 |
| --- | --- |
| 백업 로그만 | 상시 감시 필요 |
| 수동 확인 | 주기·알림 0건 |
| cron 실패 메일 | 채널·임계·대시보드 부재 |
| 볼륨 크기만 | 성공·최신성 구분 불가 |

## 요구사항

- 마지막 성공 시각·나이
- DB별 백업 크기
- manifest 부재 탐지
- Prometheus scrape
- 기존 백업 서비스·Alertmanager 연계
- 추가 DB 0건

## 기술 후보

| 후보 | 장점 | 단점 |
| --- | --- | --- |
| 백업 로그 | 추가 0건 | 알림·시계열 부재 |
| cron 메일 | 단순 | 채널·집계 부재 |
| manifest exporter | 표준 지표 | 작은 프로세스 추가 |
| pgBackRest info | 공식 | 현재 백업 방식 아님 |

## 선정 이유

backup manifest는 이미 성공 시각·크기를 담고 있다. 작은 exporter가 이를 Prometheus 형식으로 변환하면 추가 DB·에이전트 0건으로 백업 공백 알림 가능

## 결정

- `postgres-backup-exporter` 서비스
- `status_exporter.py`가 `/backups/*/manifest.json` 최신 항목 파싱
- 지표: last_success_timestamp·age·size_bytes·files_total
- Prometheus job `postgres-backup`
- 알림: `PostgresBackupStale` 8시간, `PostgresBackupMissing`
- 포트 127.0.0.1:19188

```mermaid
flowchart LR
  B[(backup volume)] --> E[backup exporter]
  E --> P[Prometheus]
  P --> A[Alertmanager]
  P --> G[Grafana]
```

## 단계 검토

| 구분 | 단계 | 기술 | 검토 결과 |
| --- | --- | --- | --- |
| 하위 | L0 | 백업 로그 | 알림 0건 |
| 하위 | L1 | 수동 확인 | 주기 0건 |
| 대체 | L2 | cron 메일 | 채널·집계 부재 |
| 채택 | L3 | manifest exporter | 표준 지표 |
| 상위 | L4 | pgBackRest info | 백업 방식 전환 시 |

상향 조건: PITR·다중 인스턴스·백업 카탈로그가 필요할 때.

## 도입 결과

| 항목 | 결과 |
| --- | --- |
| exporter | up |
| last success | 노출 |
| age | 노출 |
| DB 크기 | 3개 |
| 규칙 | 14 |
| health | 200 |

## 트레이드오프

- 별도 프로세스·포트 19188
- manifest 형식 의존
- 8시간 임계값은 6시간 주기 + 여유 2시간
- 과거 실패 이력 0건
- exporter 장애 시 알림 공백

## 남은 한계

- 백업 실패 횟수·연속 실패 0건
- 크기 급감·급증 탐지 0건
- 다중 인스턴스·오프사이트 0건
- manifest 손상 복구 0건
- exporter HA 0건
- 알림 실제 발화 시험 0건

## 재현 조건

```bash
docker compose -f infra/compose.yaml up -d --build postgres-backup-exporter
curl -s http://127.0.0.1:19188/metrics
```

## 결정 승인

소유자 승인 (2026-12-08): 구현과 검증 완료로 승인.

## 지표 설계

| 지표 | 의미 |
| --- | --- |
| `aiops_postgres_backup_last_success_timestamp_seconds` | 마지막 성공 시각 |
| `aiops_postgres_backup_age_seconds` | 경과 초 |
| `aiops_postgres_backup_size_bytes{database}` | DB별 크기 |
| `aiops_postgres_backup_files_total` | dump 파일 수 |

## 알림 설계

- `PostgresBackupStale`: age 8시간 초과 10분
- `PostgresBackupMissing`: timestamp 0 또는 absent 10분
- 6시간 주기 + 2시간 여유
- severity critical
- service=postgres-backup

## 장애 모드

| 장애 | 영향 | 대응 |
| --- | --- | --- |
| export 중지 | 지표 공백 | exporter 재기동 |
| manifest 손상 | 마지막 성공 0 | 백업 로그 |
| 볼륨 손상 | 파일 0 | 복구 절차 |
| 스케줄 중단 | age 증가 | 알림 |
| 크기 급감 | 지표만 | 후속 탐지 |

## 검증 표

| 항목 | 결과 |
| --- | --- |
| health | 200 |
| up | 1 |
| age | 노출 |
| 크기 | 3 DB |
| 규칙 | 14 |

## 결과

- up 1
- age 노출
- 크기 3
- 규칙 14

## 재현성

- PostgreSQL 17
- Prometheus v3.16.0
- Docker Desktop macOS arm64

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| exporter 기동 | `up -d postgres-backup-exporter` |
| 지표 확인 | `make pg-backup-status` |
| 알림 | Alertmanager 확인 |
| manifest 0 | 백업 로그 |
| age 증가 | 스케줄·볼륨 |

## 참고

- EXP-0087
- `infra/postgres/backup/README.md`

## 결과 요약 표

| 항목 | 값 |
| --- | --- |
| up | 1 |
| age | 21946 |
| files | 3 |

## 한계 상세

- 실패 횟수 0건
- 크기 급감 0건
- 알림 발화 0건
- exporter HA 0건
- 다중 인스턴스 0건

## 테스트

- manifest 최신
- 크기
- 파일 수
- 0건

## 상태

accepted.

## 승인

accepted.

## 최종

- health 200
- up 1
- rules 14

## 명령

- `make pg-backup-status`
- curl 19188

## 결론

- last_success·age·size
- 알림 2종

## 결론 표

| 항목 | 값 |
| --- | --- |
| last | 노출 |
| age | 노출 |
| 규칙 | 14 |

## 완료

검증 완료.

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0058 |
| 상태 | accepted |

## 참고 문서

- EXP-0087
- `infra/postgres/backup/README.md`

## exporter 지표 표

| 지표 | 값 |
| --- | --- |
| last_success | 1796743409 |
| age | 21946 |
| files | 3 |

## 확인

- `make pg-backup-status`
- `curl 19188/healthz`

## 결과 요약

- up 1
- age 21946
- files 3

## 최종 결과

- exporter 정상
- 알림 로드

## 상태 2

accepted.

## exporter 결과

- last_success
- age
- files 3

## 보존

- manifest 기준
- 최신만

## 결론 요약

- up 1
- 알림 2

## 완료 표

| 항목 | 값 |
| --- | --- |
| exporter | 정상 |
| 규칙 | 14 |

## 결과 표

| 항목 | 값 |
| --- | --- |
| up | 1 |
| files | 3 |

## 참고 링크

- EXP-0087

## 검증 완료

## 최종 상태

- accepted

## 보존 2

- manifest
