---
id: ADR-0075
title: DB 백업의 Docker 디스크 밖 보관(호스트 bind mount)과 intelligence-db 백업
status: accepted
tech: []
date: 2026-12-10
phase: Phase 16
supersedes:
---

## 문제

- 2026-12-10 15:33:47 KST 공유 Colima VM의 Docker 상태 전체 삭제(컨테이너·이미지·볼륨 전부, 행위자 미확인, `docs/evidence/2026-12-10/docker-wipe/`)에서 DB 백업 볼륨 `postgres-backup-data`가 DB 볼륨과 같은 `/var/lib/docker` 디스크라서 함께 소실. 백업이 원본과 같은 장애 영역(failure domain)이라 복구 수단 0건
- 백업 범위가 target `postgres`(chat·orchestrator·usage)뿐. 분석 시스템 `intelligence-db`(실험 인시던트 스키마 `p7_*`·`p8_*`·`p9_*`)는 백업 0건이라 같은 삭제에서 실험 데이터 소실
- 기존 서비스는 복원 검증이 table 수만 비교(행 수 비교 0건)

## 기존 방식

| 항목 | 내용 |
| --- | --- |
| 보관 위치 | Docker 이름 있는 볼륨 `postgres-backup-data` (VM 디스크) |
| 범위 | `postgres` 서버 3개 DB. intelligence-db 제외 |
| 복원 검증 | 임시 DB 복원, table 수 비교 |
| 상태 지표 | 단일 계열(`last_success`·`age`·DB별 `size`) |
| 기반 이미지 | `postgres:17-alpine` 부동 태그 + `age=1.2.1-r10` 고정 |

## 측정 근거

원시: `docs/evidence/2026-12-10/off-disk-backups/`, 재현은 EXP-0101.

| 측정 | 결과 | 원시 |
| --- | --- | --- |
| Colima 홈 디렉터리 마운트 | `virtiofs (rw,relatime)`, 설정 `mounts: []`(기본), `vmType: vz`, `mountType: virtiofs` | `environment-checks.txt` |
| 백업 컨테이너 마운트 | `/backups` = 호스트 `~/.local/state/aiops/backups` bind, rw. 이름 있는 백업 볼륨 0개 | `environment-checks.txt` |
| 호스트 파일 권한·소유 | 디렉터리 700, 파일 600, 소유자 호스트 사용자(컨테이너 root가 써도 virtiofs가 호스트 사용자로 매핑) | `host-listing.txt` |
| 실데이터 백업(`make backup-now`) | 총 2.097 s(두 서비스 컨테이너 기동 포함). chat 21,406 B, orchestrator 19,490 B, usage 12,440 B, intelligence 2,911,508 B(DB 63 MB, table 보유 스키마 37개(public 포함)) | `backup-now.txt`, `host-listing.txt` |
| 실데이터 복원 검증(`make backup-restore-check STRICT=1`) | 총 4.425 s. postgres `chat` table 7=7·행 8=8. intelligence table 925=925·행 3,380=3,380, 불일치 0, 복원 2.149 s | `backup-restore-check.txt` |
| Docker 상태 삭제 생존 시험 | 시험 서버(전용 볼륨) 백업 → 컨테이너·볼륨 삭제 → 새 서버에 호스트 파일만으로 복원. 3 table 행 50,000·1,234·7 일치. 백업 0.493 s, 복원 0.309 s, 파일 1,099,160 B, 호스트 sha256 = manifest | `wipe-drill-out/drill.log`, `result.json` |
| 호스트 파일 시스템 감지 | exporter `aiops_postgres_backup_off_vm_disk{fstype="virtiofs"} 1`, Prometheus `up{job="postgres-backup"}=1`, set별 age 2계열 | `prometheus-queries.txt` |
| 기존 알림 규칙 | 규칙 파일 변경 0건. `promtool check rules` 19개 성공. 단위 시험: set별 시계열로 `PostgresBackupMissing`·`PostgresBackupStale` 발화 | `backup-alert-per-set.out` |
| 결함 발견·수정 | 복호화 검증 `age -d \| pg_restore -l`이 1 MB급 dump에서 `pg_restore -l`이 목차만 읽고 종료해 SIGPIPE, `pipefail`로 백업 실패. 나머지를 비우도록 수정 후 통과 | EXP-0101 §결과 |
| 기반 이미지 표류 | `postgres:17-alpine`이 Alpine 3.25(age 1.4.0)로 이동해 `age=1.2.1-r10` 고정 빌드 실패 → `postgres:17-alpine3.25` + `age=1.4.0-r0` | EXP-0101 §결과 |

## 요구사항

- 백업이 Docker 볼륨·VM 디스크 삭제에서 살아남을 것
- 암호화(age)·상태 지표·기존 알림 유지, 기존 백업 자동 삭제 중단(R10)
- intelligence-db(실험 스키마 포함)를 같은 방식으로 백업
- 복원은 실제 DB를 덮어쓰지 않는 임시 DB로 검증, table 수에 더해 행 수 비교
- 새 게이트 기술·새 외부 서비스 0건(R2)

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 호스트 디렉터리 bind mount(virtiofs). Docker 디스크와 장애 영역 분리, 추가 컴포넌트 0개(서비스 1개는 intelligence-db 전용 백업 컨테이너) |
| 하위 대안: Docker 이름 있는 볼륨 유지(기존) | 기각: 2026-12-10 삭제에서 백업까지 소실(`docker-wipe/state-after.txt`: 볼륨 목록에 buildx 상태 1개만 잔존). 장애 영역 동일 |
| 동급 대체 1: 컨테이너에서 호스트로 복사하는 작업(`docker cp`·호스트 launchd + rsync) | 기각: 호스트 스케줄러·복사 시점 추가, 볼륨 사본과 호스트 사본의 불일치 가능성, 복사 사이 구간(최대 한 주기)의 호스트 사본 0건. bind mount는 쓰는 즉시 호스트 파일 |
| 동급 대체 2: 호스트 `pg_dump` cron | 기각: 호스트에 PostgreSQL 클라이언트·age 설치 의존, 컨테이너 네트워크 밖 접속 필요, 기존 스크립트·exporter와 이원화 |
| 상위: S3 호환 저장소(Floci S3) | 기각: R2 AWS 서비스 허용 목록은 SQS·SSM만. Floci는 VM 안 컨테이너라 같은 `/var/lib/docker` 디스크, 내구성 증가 0 |
| 상위: 실제 AWS S3·원격 NAS·클라우드 동기화 | 보류(범위 밖): 외부 계정·비용·망 전송 필요. 호스트 디스크 손실에 대응하려면 필요하므로 상향 조건 참조 |
| 상위: WAL 아카이빙·pgBackRest(PITR) | 보류: 이 사고의 원인은 RPO가 아니라 보관 위치. RPO 6시간이 실험 데이터 손실 허용치를 넘는다는 측정이 선행 조건 |
| 선택 | 호스트 bind mount. 환경 변수 `AIOPS_BACKUP_DIR`로 위치 변경, 기본 `~/.local/state/aiops/backups` |
| 상향 조건 | 호스트 디스크 손실·호스트 교체 사고 1회 발생, 또는 `~/.aiops/age.key`와 백업이 같은 호스트에만 있어 복구 불가 사례 발생 시 호스트 밖 사본(원격 객체 저장소·외장 디스크, 별도 ADR) 검토 |

## 기술 후보

| 후보 | 비고 |
| --- | --- |
| 호스트 bind mount (virtiofs) | 채택. Docker bind mount는 호스트 파일을 컨테이너에 노출하며 컨테이너·볼륨 삭제와 무관(<https://docs.docker.com/engine/storage/bind-mounts/>). Colima `vz`+`virtiofs`는 홈 디렉터리를 VM에 마운트(<https://colima.run/docs/configuration>, <https://github.com/abiosoft/colima/blob/main/embedded/defaults/colima.yaml>), 실측 rw |
| 호스트 복사 작업 | 기각(위 표) |
| Floci S3 | 기각(R2). 실제 AWS는 범위 밖 |
| WAL 아카이빙·pgBackRest | 보류 |
| `pg_dump -Fc`(intelligence-db) | 채택(기존 방식 재사용). 한 DB의 모든 스키마 포함(<https://www.postgresql.org/docs/17/app-pgdump.html>). `pg_restore`는 임시 DB 복원에 사용(<https://www.postgresql.org/docs/17/app-pgrestore.html>) |
| age 암호화 | 유지(ADR-0059). 공식 <https://github.com/FiloSottile/age>. 1.4.0은 양자 컴퓨터 경고를 stderr에 출력(동작 영향 0) |

## 선정 이유

- 장애 영역 분리를 가장 적은 변경으로 달성: compose의 볼륨 한 줄을 bind mount로 교체하고 컨테이너·스케줄러 추가 0개
- 실측으로 확인: 호스트 마운트 rw, 소유·권한 정상, 암호화 유지, Docker 볼륨·컨테이너 삭제 뒤 호스트 파일만으로 복원 일치
- intelligence-db는 같은 스크립트·이미지·재시도 루프 재사용. 서버가 달라 접속 정보가 다르므로 서비스를 분리해 한쪽 DB 장애가 다른 쪽 백업을 막지 않도록 구성
- set 라벨을 추가해 기존 알림 규칙을 고치지 않고 set별 평가(규칙 파일 변경 0건)

## 도입 결과

| 변경 | 내용 |
| --- | --- |
| `infra/compose.yaml` | 이름 있는 볼륨 `postgres-backup-data` 삭제, `postgres-backup`·exporter가 `${AIOPS_BACKUP_DIR:-${HOME}/.local/state/aiops/backups}` bind mount. 서비스 `intelligence-db-backup` 추가(DB `intelligence`, `BACKUP_SET=intelligence-db`). exporter `BACKUP_SETS` |
| `infra/postgres/backup/backup.sh` | `BACKUP_SET` 하위 디렉터리, `umask 077`·디렉터리 700, `.tmp-*`에 쓰고 완성 후 이름 변경(복원·exporter가 미완성 백업을 보지 못함), 복호화·목차 검증 |
| `infra/postgres/backup/restore-check.sh` | table별 행 수 비교(`RESTORE_CHECK_ROWS_STRICT=1`이면 불일치 실패), 복원 시간 출력, schema 한정 table 수 |
| `infra/postgres/backup/status_exporter.py` | `BACKUP_SETS` 지정 시 `set` 라벨, 백업 없는 set은 last_success 0, `aiops_postgres_backup_off_vm_disk` |
| `infra/postgres/backup/backup.Dockerfile` | `postgres:17-alpine3.25`·`age=1.4.0-r0` 고정 |
| `Makefile` | `backup-now`, `backup-restore-check` |
| `infra/inventory.toml`, `.gitignore` | `intelligence-db-backup` 등재, 저장소 안 백업 경로 제외 |
| `docs/guides/colima-host.md` | 복구 순서 절 |

기존 `postgres-backup-data` 볼륨은 이미 삭제된 상태라 이전 백업 이관 대상 0건. 레이아웃이 `<root>/<시각>`에서 `<root>/<set>/<시각>`으로 바뀜(복원 스크립트는 `BACKUP_SET`으로 선택).

후속 안전 조치: R10에 따라 기존 백업 자동 삭제 중단(`BACKUP_KEEP` 미적용). 복호화 실패 시 생성한 임시 평문만 정리하고 기존 평문 백업은 보존. 독립 매체 사본·별도 보관 키 회수·복원은 미검증이며 운영 절차는 `infra/postgres/backup/README.md` 참조.

## 트레이드오프

- 호스트 디스크가 새 단일 장애점. 호스트 파일은 같은 맥의 Time Machine 등 호스트 백업에 의존하나 이 저장소에서 미측정
- `age` 개인 키(`~/.aiops/age.key`)가 같은 호스트에 위치해 호스트 손실 시 백업이 남아도 복호화 불가
- 백업 자동 삭제 중단으로 호스트 용량 사용량 증가 가능. 삭제는 사용자 승인 뒤 수동 수행. `make backup-usage`(`usage-report.sh`)가 사용량과 정리 후보를 읽기 전용으로 보고하며 삭제 0건
- 서비스 1개 추가(128 MiB 한도). 호스트 용량 모델(ADR-0074)의 한도 합계에 반영 필요
- `--no-privileges` dump는 GRANT를 담지 않아 intelligence-db 복원 뒤 `provision-reader.sh` 재실행 필요(ADR-0073)

## 남은 한계

- 호스트 디스크 손실·맥 교체·도난 대응 미검증. 독립 호스트 밖 사본 존재 여부 미확인
- 개인 키 단일 호스트 보관. 키 분실 시 전 백업 복구 불가
- RPO 최대 6시간, PITR 0건
- 시험 범위: 호스트 마운트 위 백업은 Docker 상태 삭제(시험 서버 모사와 이번 사고 사후 확인) 기준으로 입증. VM 디스크 삭제를 실제 `aiops` 데이터로 재현한 시험 0건(파괴적이라 미실행)
- postgres set의 실데이터는 삭제 직후 재기동한 최소 상태(chat table 7·행 8). 대용량 대상 측정은 intelligence-db(63 MB)뿐
- 행 수 비교는 원본이 백업 뒤 변경되면 불일치로 보고. 시험은 정지 구간에서 불일치 0
- macOS 호스트 절전·마운트 해제 중 백업 쓰기 실패 시 동작 미측정(백업 실패는 `PostgresBackupStale` 8시간 뒤 탐지)
- 알림 적재 경로: 규칙은 단위 시험(`promtool test rules`)으로만 검증, 실제 알림 발송 시험 0건

## 재현 조건

```bash
make backup-now
make backup-restore-check STRICT=1
bash docs/evidence/2026-12-10/off-disk-backups/wipe-drill.sh /tmp/wipe-drill-out
docker run --rm --entrypoint promtool -v $PWD/infra/prometheus:/p -v $PWD/docs/evidence/2026-12-10/off-disk-backups:/t prom/prometheus:v3.16.0 test rules /t/backup-alert-per-set.test.yml
```

환경: Colima(vz, virtiofs) macOS arm64, Compose 프로젝트 `aiops`, 2026-12-10 재구축 직후 스택. 전체 절차와 원시 출력은 EXP-0101.

## 독립 매체 사본 시도 (2026-12-11)

- 후보: Google Drive 동기화 폴더(암호문만, 키 제외). 쓰기 권한 거부(`Permission denied`)로 사본 0건, 권한 우회 미시도
- 외장 볼륨 0개. 독립 매체 사본·별도 키 보관은 여전히 미검증
