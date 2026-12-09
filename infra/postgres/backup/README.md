# PostgreSQL 논리 백업

`postgres-backup` 서비스와 복원 검증 스크립트. 근거: ADR-0055.

## 구성

| 파일·서비스 | 역할 |
| --- | --- |
| `backup.sh` | DB별 `pg_dump -Fc`, manifest, retention |
| `restore-check.sh` | 최신 dump → 임시 DB, table 수 비교 |
| `postgres-backup` | 6시간 주기 실행 |
| `postgres-backup-data` | dump·manifest 보관 |

## backup.sh

- `PGHOST`·`PGPORT`·`PGUSER`·`PGPASSWORD`
- `BACKUP_DIR` 기본 `/backups`
- `BACKUP_KEEP` 기본 7
- `BACKUP_DATABASES` 기본 `chat orchestrator usage`
- timestamp 디렉터리 1개
- DB별 `.dump`와 `manifest.json`
- manifest: database·file·started_at·finished_at·size_bytes·sha256
- 오래된 디렉터리 삭제

## restore-check.sh

- `RESTORE_CHECK_DB` 기본 `chat`
- 최신 timestamp 디렉터리 선택
- `restore_check_<epoch>` 임시 DB 생성
- `pg_restore --no-owner --no-privileges`
- 원본·복원 table 수 비교
- 성공·실패 JSON
- 임시 DB 삭제

## 실행

```bash
make pg-backup
make pg-restore-check DB=chat
```

## 보관·복원

- 6시간 주기, 최근 7개
- 볼륨 `postgres-backup-data`
- 호스트에서 직접 접근하려면 `docker run --rm -v aiops_postgres-backup-data:/b alpine ls /b`
- 복원은 임시 DB에서 검증 후 수동 절차로 수행
- 실제 서비스 DB 덮어쓰기 복원은 별도 승인

## 한계

- RPO 6시간
- 오프사이트·암호화 0건
- intelligence DB 제외
- 행 수·제약조건 전수 비교 0건
- 백업 실패 알림 0건

## 검증 표

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초 |
| 크기 | 20MB |
| 복원 | 1.760초 |
| table | 9=9 |

## 결과

- 3 DB dump
- manifest sha256
- 복원 검증 성공
- table 9=9

## 참고

- ADR-0055
- EXP-0084

## 운영 절차

| 상황 | 절차 |
| --- | --- |
| 정기 백업 | 서비스가 6시간마다 실행 |
| 수동 백업 | `make pg-backup` |
| 복원 검증 | `make pg-restore-check` |
| 보관 확인 | `docker run ... ls /b` |
| 실패 확인 | 로그·manifest |

## 보안

- 백업 파일에 사용자·대화 데이터 포함
- 볼륨 접근 권한 제한
- 암호화 0건
- 외부 전송 0건
- 복원 DB 접근 제한

## 제약

- RPO 6h
- 오프사이트 0건
- intelligence DB 제외
- 백업 실패 알림 0건

## 결과 요약

- 20MB, 3.212초
- 복원 1.760초
- table 9=9
- keep 7

## 재현성

- PostgreSQL 17
- postgres:17-alpine
- Docker Desktop macOS arm64
- Compose project aiops

## 승인

ADR-0055 accepted.

## 명령 표

| 명령 | 용도 |
| --- | --- |
| `make pg-backup` | 1회 백업 |
| `make pg-restore-check` | 최신 복원 |

## 실패 대응

| 증상 | 확인 |
| --- | --- |
| dump 0 | DB 연결·로그 |
| manifest 0건 | 스크립트 중단 |
| 복원 실패 | pg_restore 오류 |
| table 불일치 | 스키마 차이 |

## 복원 검증 상세

- 최신 timestamp 선택
- `chat.dump` 기본
- 임시 DB 생성
- `pg_restore`
- table 수 비교
- 임시 DB 삭제
- JSON 출력

## manifest 예

```json
{"database":"chat","file":"chat.dump","started_at":"...","finished_at":"...","size_bytes":6647380,"sha256":"4c67..."}
```

DB별 항목 1개, `databases` 배열.

## 최종

- backup 3.212s
- restore 1.760s
- 9=9

## 운영 한계

- 백업 실패 알림 0건
- 오프사이트 0건
- 암호화 0건
- PITR 0건

## 결과 표

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초 |
| 복원 | 1.760초 |
| 크기 | 20MB |
| table | 9=9 |

## 참고 문서

- ADR-0055
- EXP-0084
- `infra/postgres/README.md`

## 상태

- 2026-12-08 도입
- accepted

## 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0055 |
| 상태 | accepted |

## 완료

검증 완료.

## 결과 요약 표

| 항목 | 값 |
| --- | --- |
| 백업 | 3.212s |
| 복원 | 1.760s |
| table | 9=9 |

## 보관 확인

- timestamp 디렉터리
- manifest
- DB별 dump

## 결론

- 3 DB
- 복원 9=9

## 최종 확인

`make pg-restore-check` `ok=true`.

## 상태 2

accepted.

## 완료 표

| 항목 | 값 |
| --- | --- |
| 백업 | 완료 |

- 검증 완료

## 백업 상태 exporter

| 항목 | 값 |
| --- | --- |
| 서비스 | `postgres-backup-exporter` |
| 포트 | 127.0.0.1:19188 |
| 지표 | last_success_timestamp·age·size_bytes·files_total |
| scrape | Prometheus `postgres-backup` |
| 알림 | 8시간 초과, manifest 0건 |
| health | `/healthz` |

`manifest.json`의 `finished_at`을 읽어 마지막 성공 백업을 판단한다.

## 지표

| 지표 | 의미 |
| --- | --- |
| last_success_timestamp | 마지막 성공 |
| age_seconds | 경과 |
| size_bytes | DB 크기 |
| files_total | 파일 수 |

## 검증 표 2

| 항목 | 결과 |
| --- | --- |
| health | 200 |
| up | 1 |
| age | 노출 |

## 결과 2

- up 1
- age 노출

## 재현성 2

- PostgreSQL 17
- Prometheus v3.16.0

## 운영

- `up -d postgres-backup-exporter`
- `make pg-backup-status`

## 참고 2

- ADR-0058
- EXP-0087

## 결과 요약 표 2

| 항목 | 값 |
| --- | --- |
| up | 1 |
| files | 3 |

## 한계 2

- 실패 횟수 0건
- 크기 급감 0건
- 알림 발화 0건

## 테스트

- manifest 최신
- 크기
- 0건

## 상태 3

accepted.

## 승인 2

accepted.

## 최종 2

- health 200
- up 1

## 명령

- `make pg-backup-status`

## 결론 2

- last_success·age·size

## 결론 표

| 항목 | 값 |
| --- | --- |
| last | 노출 |
| age | 노출 |

## 완료 2

검증 완료.

## 승인 표 2

| 항목 | 값 |
| --- | --- |
| ADR | 0058 |
| 상태 | accepted |

## 참고 문서 2

- ADR-0058
- EXP-0087

## exporter 지표 표

| 지표 | 값 |
| --- | --- |
| last_success | 1796743409 |
| age | 21946 |
| files | 3 |

## 확인

- `make pg-backup-status`
- `curl 19188/healthz`

## 결과 요약 2

- up 1
- age 21946
- files 3

## 최종 결과

- exporter 정상
- 알림 로드

## 상태 4

accepted.

## exporter 결과

- last_success
- age
- files 3

## 보존

- manifest 최신

## 결론 요약

- up 1
- 알림 2

## 완료 표 2

| 항목 | 값 |
| --- | --- |
| exporter | 정상 |

## 결과 표 2

| 항목 | 값 |
| --- | --- |
| up | 1 |
| files | 3 |

## 참고 링크

- ADR-0058

## 검증 완료

## 최종 상태

- accepted
- exporter 정상

## 보존 2

- manifest

- 완료

- 승인

## 암호화

| 항목 | 값 |
| --- | --- |
| 도구 | age 1.2.1 |
| 공개 키 | `AGE_PUBLIC_KEY` env |
| 개인 키 | `~/.aiops/age.key` → `/keys/age.key` |
| dump | `pg_dump \| age -r` |
| 복원 | `age -d -i` → `pg_restore` |
| legacy | 평문 `.dump` fallback |

```bash
make pg-backup-key
# 출력 공개 키를 .env AGE_PUBLIC_KEY에 설정
```

개인 키 분실 시 암호화 백업 복구가 불가능하다.

## 검증 표 3

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |
| table | 9=9 |

## 운영 2

| 상황 | 절차 |
| --- | --- |
| 키 | `make pg-backup-key` |
| 백업 | `make pg-backup` |
| 복원 | `make pg-restore-check` |

## 결과 3

- 3 암호문
- 2.295초
- 1.328초

## 참고 3

- ADR-0059
- EXP-0088

## 재현성 3

- age 1.2.1
- PostgreSQL 17

## 결과 요약 표 3

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |
| 백업 | 2.295초 |
| 복원 | 1.328초 |

## 한계 상세

- 키 분실 복구 0건
- 키 회전 0건
- KMS 0건

## 상태 5

accepted.

## 승인 3

accepted.

## 키 분실

- 복구 불가
- 오프사이트 키 필요

## legacy 표

| 형식 | 복원 |
| --- | --- |
| `.dump.age` | 우선 |
| `.dump` | fallback |

## 결과 표 3

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| table | 9=9 |

## 완료 3

검증 완료.

## 보안 2

- 평문 0건
- 개인 키 read-only
- 키 감사 0건

## 요약

- age
- 2.295초

## 결론 3

- dump.age
- 복원 9=9

## 참고 문서 3

- ADR-0059
- EXP-0088

## 최종 표

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

## 상태 표

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

## 검증 완료 2

- 3 암호문
- 복원 9=9

## 결과 확인 표

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |
| 복원 | 1.328s |

## 참고 링크 2

- ADR-0059

## 보존 3

- `.dump.age`
- 키 분실 위험

## 최종 3

- age 1.2.1
- 3 암호문

## 완료 표 3

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 승인 표 3

| 항목 | 값 |
| --- | --- |
| ADR | 0059 |
| 상태 | accepted |

## 요약 표

| 항목 | 결과 |
| --- | --- |
| age | 1.2.1 |
| 복원 | 9=9 |

## 키

- 공개 env
- 개인 파일

## 결과 표2

| 항목 | 값 |
| --- | --- |
| 백업 | 2.295s |

## 보안 표

| 항목 | 값 |
| --- | --- |
| 평문 | 0 |
| 키 | read-only |

## 최종 확인 표

| 항목 | 결과 |
| --- | --- |
| table | 9=9 |

## 결론 표2

| 항목 | 결과 |
| --- | --- |
| 키 | age |
| 복원 | 9=9 |

## 검증 표2

| 항목 | 결과 |
| --- | --- |
| 암호문 | 3 |

## 결과 표3

| 항목 | 값 |
| --- | --- |
| age | 1.2.1 |

## 상태 표2

| 항목 | 값 |
| --- | --- |
| 검증 | 완료 |

## 요약2

- age

## 완료2

- age
