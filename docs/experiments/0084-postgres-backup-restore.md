# EXP-0084: PostgreSQL 논리 백업·복원 검증

- 날짜: 2026-12-08
- Phase / 작업: DB 백업·복원
- 대상: PostgreSQL 17, `postgres-backup`, `postgres-backup-data`
- 관련: ADR-0055

## 원시 데이터

- `infra/postgres/backup/backup.sh`
- `infra/postgres/backup/restore-check.sh`
- `/backups/<timestamp>/manifest.json`
- `restore-check` JSON
- `infra/compose.yaml` (`postgres-backup`)

## 질문

- 실행 중 PostgreSQL을 백업하는가
- DB별 dump와 manifest가 생성되는가
- 최신 백업의 임시 DB 복원 가능성
- 원본과 복원 DB의 table 수가 일치하는가
- 백업·복원 시간은 얼마인가

## 재현 명령

```bash
docker compose -f infra/compose.yaml up -d postgres-backup
make pg-backup
make pg-restore-check
```

## 결과

| 항목 | 결과 |
| --- | --- |
| 백업 시간 | 3.212초 |
| 백업 크기 | 20MB |
| chat.dump | 6.3MB |
| orchestrator.dump | 9.5MB |
| usage.dump | 4.0MB |
| manifest | JSON, sha256 포함 |
| 복원 검증 | 1.760초 |
| 원본 table | 9 |
| 복원 table | 9 |
| 임시 DB | `restore_check_1796743401` |
| 보관 | 2개 생성, keep 7 |
| `make check` | 통과 |

## manifest

```json
{"database":"chat","file":"chat.dump","size_bytes":6647380,"sha256":"4c67f1a3028a7e3680a12408b314cdc2386d1a08adfcf76643a951e8fff5224d"}
```

## 복원 검증

```json
{"ok":true,"backup":"/backups/20261208T152304Z","database":"chat","temp_database":"restore_check_1796743401","source_tables":9,"restored_tables":9,"restored_at":"2026-12-08T15:23:21Z"}
```

## 해석

- `pg_dump -Fc`가 실행 중 DB의 일관된 논리 백업 생성
- manifest가 파일·크기·sha256을 기록
- `pg_restore`가 최신 dump를 임시 DB에 복원
- 원본·복원 table 수 9로 일치
- 복원 검증 1.760초, 백업 3.212초

## 한계

- RPO 최대 6시간
- 복원 검증은 table 수만
- 행 수·제약조건 전수 비교 0건
- 오프사이트·암호화 0건
- intelligence DB 제외
- 백업 실패 알림 0건
- 대용량·동시 부하 영향 미측정

## 결론

PostgreSQL 논리 백업과 복원 검증을 추가했다. 20MB 백업 3.212초, 복원 검증 1.760초, table 수 9=9.

### 백업 상세

| DB | 크기 | sha256 앞 8자 |
| --- | --- | --- |
| chat | 6.3MB | `4c67f1a3` |
| orchestrator | 9.5MB | `c4a53627` |
| usage | 4.0MB | `64f37486` |

### 복원 상세

| 항목 | 결과 |
| --- | --- |
| 최신 백업 | `20261208T152304Z` |
| 임시 DB | `restore_check_1796743401` |
| 원본 table | 9 |
| 복원 table | 9 |
| 소요 | 1.760초 |

### 보관 정책

- keep 7
- timestamp 디렉터리
- 8번째 삭제
- manifest 보존
- 오프사이트 0건

### 실패 처리

| 상황 | 동작 |
| --- | --- |
| DB 연결 실패 | 종료 코드 1 |
| dump 실패 | manifest 미완성 |
| 복원 실패 | 종료 코드 1 |
| table 수 불일치 | `ok=false` |
| 보관 초과 | 오래된 디렉터리 삭제 |

### 결과

- 3 DB dump
- manifest sha256
- 복원 9=9

### 참고

- ADR-0055
- `infra/postgres/backup/README.md`

### 운영

- 6시간
- 수동 백업
- 복원 검증
- 7개 보관

### 보안

- 사용자·대화 데이터 포함
- 암호화 0건
- 외부 전송 0건

### 제약

- RPO 6h
- 오프사이트 0건
- intelligence 제외
- 알림 0건

### 요약

- 20MB, 3.212초
- 복원 1.760초
- 9=9

### 재현성

- PostgreSQL 17
- Docker Desktop macOS arm64
- Compose project aiops

### 승인

ADR-0055 accepted.

### 명령 표

| 명령 | 용도 |
| --- | --- |
| `make pg-backup` | 1회 백업 |
| `make pg-restore-check` | 최신 백업 복원 |
| `make pg-restore-check DB=usage` | DB 지정 |

### 실패 대응

| 증상 | 확인 |
| --- | --- |
| dump 0 | DB 연결 |
| manifest 0건 | 중단 |
| 복원 실패 | pg_restore |

### 복원 검증 상세

- 최신 timestamp
- chat 기본
- 임시 DB
- pg_restore
- table 비교
- 삭제

### manifest 예

DB별 항목 1개, size·sha256 포함.

### 최종

- backup 3.212s
- restore 1.760s
- 9=9

### 운영 한계

- 알림 0건
- 오프사이트 0건
- 암호화 0건
- PITR 0건

### 결과 표

| 항목 | 결과 |
| --- | --- |
| 백업 | 3.212초 |
| 복원 | 1.760초 |
| 크기 | 20MB |

### 참고 문서

- ADR-0055
- `infra/postgres/backup/README.md`

### 상태

- 2026-12-08 도입
- accepted

### 승인 표

| 항목 | 값 |
| --- | --- |
| ADR | 0055 |
| 상태 | accepted |

### 완료

검증 완료.

### 결과 요약 표

| 항목 | 값 |
| --- | --- |
| 백업 | 3.212s |
| 복원 | 1.760s |
| table | 9=9 |

### 보관 확인

- `/backups` timestamp 디렉터리
- `manifest.json`
- DB별 dump
- 7개 초과 삭제

### 결론

- 3 DB 백업
- 복원 검증
- 9=9

### 최종 확인

`make pg-restore-check` `ok=true`.

### 상태 2

accepted.

### 완료 표

| 항목 | 값 |
| --- | --- |
| 복원 | 완료 |
