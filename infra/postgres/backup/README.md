# PostgreSQL 논리 백업

`postgres-backup`·`intelligence-db-backup` 서비스, 복원 검증 스크립트, 상태 exporter. 근거: ADR-0055(백업), ADR-0058(상태 exporter), ADR-0059(age 암호화), ADR-0075(호스트 디스크 보관·intelligence-db).

## 구성

| 파일·서비스 | 역할 |
| --- | --- |
| `backup.sh` | DB별 `pg_dump -Fc` → age 암호화, 복호화·목차 읽기 확인, `manifest.json`, retention. 미완성 백업은 `.tmp-*`로 쓰고 완성 뒤 이름 변경 |
| `restore-check.sh` | 최신 dump → 임시 DB `restore_check_<epoch>`, table 수와 table별 행 수 비교, 임시 DB 삭제 |
| `status_exporter.py` | `manifest.json`으로 set별 마지막 성공·나이·크기, 백업 디렉터리의 호스트 파일 시스템 여부 노출 |
| `postgres-backup` | set `postgres`: DB `chat orchestrator usage`, 6시간 주기 |
| `intelligence-db-backup` | set `intelligence-db`: DB `intelligence` 전체(실험 스키마 포함), 6시간 주기 |
| `postgres-backup-exporter` | `127.0.0.1:19188`, Prometheus job `postgres-backup` |

## 보관 위치

- 호스트 디렉터리 `${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}`를 `/backups`에 bind mount (virtiofs). Docker 볼륨·VM 디스크 밖이라 Docker 상태 삭제 뒤에도 유지
- 배치: `<set>/<UTC 시각>/{<db>.dump.age, manifest.json}`, set별 최근 `BACKUP_KEEP`(기본 7)개
- 권한: 디렉터리 700, 파일 600, 소유자는 호스트 사용자
- 개인 키 `~/.aiops/age.key`(호스트)는 백업 디렉터리와 같은 호스트 디스크에 위치. 분실 시 복원 불가

## 환경 변수

| 변수 | 기본 | 의미 |
| --- | --- | --- |
| `PGHOST`·`PGPORT`·`PGUSER`·`PGPASSWORD` | `postgres`·5432·`postgres`·`postgres` | 대상 서버 |
| `BACKUP_DIR` | `/backups` | 백업 루트 |
| `BACKUP_SET` | 빈 값 | 루트 아래 set 하위 디렉터리. 빈 값이면 평면 배치 |
| `BACKUP_KEEP` | 7 | 보관 개수 |
| `BACKUP_DATABASES` | `chat orchestrator usage` | dump할 DB 목록 |
| `AGE_PUBLIC_KEY` | 필수 | 암호화 공개 키 |
| `AGE_IDENTITY_FILE` | `/keys/age.key` | 복호화·검증용 개인 키 |
| `RESTORE_CHECK_DB` | `chat` | 복원 검증 대상 DB |
| `RESTORE_CHECK_ROWS_STRICT` | 0 | 1이면 행 수 불일치도 실패 |
| `BACKUP_SETS` (exporter) | 빈 값 | 공백 구분 set 목록. 있으면 `set` 라벨 지표 |

## 명령

| 명령 | 용도 |
| --- | --- |
| `make backup-now` | 두 set 백업 1회, 호스트 파일 목록 출력 |
| `make backup-restore-check [STRICT=1]` | 두 set 최신 백업을 임시 DB로 복원해 table·행 수 비교 |
| `make pg-backup`·`make pg-restore-check DB=chat` | `postgres` set 단독(기존) |
| `make pg-backup-key` | age 키 생성 |
| `make pg-backup-status` | exporter 지표 |

## 지표

| 지표 | 의미 |
| --- | --- |
| `aiops_postgres_backup_last_success_timestamp_seconds{set}` | 마지막 성공. 백업 없으면 0 |
| `aiops_postgres_backup_age_seconds{set}` | 경과 초. 백업 없으면 -1 |
| `aiops_postgres_backup_size_bytes{set,database}` | 최신 dump 크기 |
| `aiops_postgres_backup_files_total{set}` | 최신 백업 dump 수 |
| `aiops_postgres_backup_off_vm_disk{fstype}` | 백업 디렉터리가 호스트 파일 시스템이면 1 |

알림 `PostgresBackupStale`·`PostgresBackupMissing`은 규칙 변경 없이 `set` 시계열별로 평가된다.

## 복원

- 정기 확인은 `make backup-restore-check`(임시 DB, 실제 DB 덮어쓰기 0건)
- 실제 DB 복원 절차와 Docker 상태 삭제 후 복구 순서: `docs/guides/colima-host.md` §DB 백업 보관과 Docker 상태 삭제 후 복구
- 실제 DB 덮어쓰기 복원은 사용자 승인 뒤에만 실행

## 한계

- 호스트 디스크 손실·`~/.aiops/age.key` 분실은 대응 0건. 호스트 밖 사본 0건
- RPO 6시간, PITR 0건
- `--no-owner --no-privileges` dump라 역할·GRANT 미포함(intelligence-db는 `provision-reader.sh`로 복구)
- 행 수 비교는 원본이 백업 뒤 변경되면 불일치로 보고(기본은 보고만)

## 참고

- ADR-0055, ADR-0058, ADR-0059, ADR-0075
- EXP-0084, EXP-0087, EXP-0088, EXP-0101
