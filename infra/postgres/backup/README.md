# PostgreSQL 논리 백업

`postgres-backup`·`intelligence-db-backup` 서비스, 복원 검증 스크립트, 상태 exporter. 근거: ADR-0055(백업), ADR-0058(상태 exporter), ADR-0059(age 암호화), ADR-0075(호스트 디스크 보관·intelligence-db).

## 구성

| 파일·서비스 | 역할 |
| --- | --- |
| `backup.sh` | DB별 `pg_dump -Fc` → age 암호화, 개인 키 접근 가능 시에만 복호화·목차 확인, `manifest.json`. 미완성 백업은 `.tmp-*`로 쓰고 완성 뒤 이름 변경 |
| `restore-check.sh` | 최신 dump → 무작위 이름의 임시 DB, table 수와 table별 행 수 비교, 생성한 임시 DB 삭제 |
| `usage-report.sh` | 백업 루트 읽기 전용 집계. set별 개수·바이트·가장 오래된·최신 시각, 파일 시스템 사용량, set별 최신 `KEEP`개를 제외한 정리 후보 목록(바이트 포함). 삭제 기능 미제공. `.tmp-*`는 집계 제외 후 별도 표시 |
| `status_exporter.py` | `manifest.json`으로 set별 마지막 성공·나이·크기, 백업 파일 시스템 위치·가용·전체 용량 노출 |
| `postgres-backup` | set `postgres`: DB `chat orchestrator usage`, 6시간 주기 |
| `intelligence-db-backup` | set `intelligence-db`: DB `intelligence` 전체(실험 스키마 포함), 6시간 주기 |
| `postgres-backup-exporter` | `127.0.0.1:19188`, Prometheus job `postgres-backup` |

## 보관 위치

- 호스트 디렉터리 `${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}`를 `/backups`에 bind mount (virtiofs). Docker 볼륨·VM 디스크 밖이라 Docker 상태 삭제 뒤에도 유지
- 배치: `<set>/<UTC 시각>/{<db>.dump.age, manifest.json}`. 기존 백업 자동 삭제 중단, 삭제는 사용자 승인 뒤 수동 수행. 정리 후보는 `make backup-usage`가 목록만 출력(`BACKUP_KEEP_NEWEST` 기본 28은 가정값, 실측 근거 아님)
- 권한: 디렉터리 700, 파일 600, 소유자는 호스트 사용자
- 개인 키 `~/.aiops/age.key`(호스트)는 백업 디렉터리와 같은 호스트 디스크에 위치. 분실 시 복원 불가

## 환경 변수

| 변수 | 기본 | 의미 |
| --- | --- | --- |
| `PGHOST`·`PGPORT`·`PGUSER`·`PGPASSWORD` | `postgres`·5432·`postgres`·`postgres` | 대상 서버 |
| `BACKUP_DIR` | `/backups` | 백업 루트 |
| `BACKUP_SET` | 빈 값 | 루트 아래 set 하위 디렉터리. 빈 값이면 평면 배치 |
| `BACKUP_KEEP` | 미사용 | 기존 설정과 무관하게 자동 삭제 중단 |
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
| `make backup-restore-check [STRICT=1]` | 두 set의 최신 백업 중 `chat`·`intelligence`만 임시 DB로 복원해 table·행 수 비교. `STRICT=1`이면 행 수 불일치 시 실패 |
| `make pg-backup`·`make pg-restore-check DB=chat` | `postgres` set 단독(기존) |
| `make backup-usage [KEEP=28]` | 읽기 전용 사용량 보고(set별 개수·바이트·최초·최신)와 수동 승인용 정리 후보 목록. 삭제·수정 0건 |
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
| `aiops_postgres_backup_filesystem_available_bytes` | 백업 루트 파일 시스템의 비특권 사용자 가용 용량 |
| `aiops_postgres_backup_filesystem_capacity_bytes` | 백업 루트 파일 시스템의 전체 용량 |

알림 `PostgresBackupStale`·`PostgresBackupMissing`은 `set` 시계열별 평가. 가용 용량 비율 20% 미만이 10분 지속되면 `PostgresBackupFilesystemSpaceLow` 경고. 이 임계값은 운영 목표이며 실측 결과나 용량 소진 예방 보장 아님. `statvfs` 실패 시 용량 지표를 0 대신 생략하며 10분 지속 시 `PostgresBackupFilesystemMetricsMissing` 경고. 전체 용량 0도 동일 경고. 자동 삭제 없이 용량 확보와 사용자 승인 뒤 수동 삭제 검토.

## 복원

- 정기 확인은 `make backup-restore-check`(임시 DB, 실제 DB 덮어쓰기 0건)
- 실제 DB 복원 절차와 Docker 상태 삭제 후 복구 순서: `docs/guides/colima-host.md` §DB 백업 보관과 Docker 상태 삭제 후 복구
- 실제 DB 덮어쓰기 복원은 사용자 승인 뒤에만 실행

## 호스트 밖 사본과 키 보관

- 독립 장애 영역의 백업 목적지와 별도 키 보관 위치 선정은 운영자 책임. 현재 목적지·사본 존재 여부 미확인
- 각 set의 완성된 시각 디렉터리 선택. 암호문과 `manifest.json`을 함께 복사하고 `.tmp-*` 제외. 기존 사본 덮어쓰기 금지
- 신뢰 가능한 원본 manifest의 각 DB 이름·파일명·SHA-256과 사본을 대조. manifest와 암호문이 함께 변조되면 해시 대조만으로 탐지 불가
- 키는 백업 사본과 접근 권한·장애 영역이 분리된 안전한 위치에 보관. 저장소·로그·공유 채널 노출 금지. 기존 키 유실 시 새 키 생성으로 기존 백업 복호화 불가
- 각 사본과 별도 보관 장소에서 회수한 키로 모든 DB를 격리된 임시 DB에 복원하고, 백업 시점의 독립 기록과 대조. 임시 평문·복원 DB의 접근 제한과 정리 필요
- 원본 DB 덮어쓰기는 별도 사용자 승인 필요. 전송·해시 일치·복호화 성공만으로 복구 가능성 보장 불가
- 독립 목적지 사본의 무결성·키 회수·복원은 미검증. 자동 전송과 키 복사 기능 미제공

## 한계

- 호스트 디스크 손실·`~/.aiops/age.key` 분실 대응 미검증. 독립 호스트 밖 사본 존재 여부 미확인
- RPO 목표 6시간, PITR 미지원. 실제 RPO 보장 미검증
- `--no-owner --no-privileges` dump라 역할·GRANT 미포함(intelligence-db는 `provision-reader.sh`로 복구)
- 행 수 비교는 원본이 백업 뒤 변경되면 불일치로 보고(기본은 보고만)

## 참고

- ADR-0055, ADR-0058, ADR-0059, ADR-0075
- EXP-0084, EXP-0087, EXP-0088, EXP-0101
