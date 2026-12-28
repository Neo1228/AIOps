# EXP-0101: DB 백업의 호스트 디스크 보관과 Docker 상태 삭제 생존 복원

- 날짜: 2026-12-10
- Phase / 작업: Phase 16 인프라 안정성
- 코드 버전: `2b6d2d1` + 미커밋 변경(ADR-0075 구현분)
- 관련 ADR: ADR-0075, ADR-0055, ADR-0058, ADR-0059

## 질문

- 백업 위치를 호스트 bind mount로 옮기면 Docker 컨테이너·볼륨 삭제 뒤에도 호스트 파일만으로 복원되는가 (암호화·권한 유지)
- intelligence-db(실험 스키마 포함)를 기존 백업과 같은 방식으로 백업·복원 검증 가능한가, 걸리는 시간과 크기는
- set 라벨 추가가 기존 알림 규칙 `PostgresBackup*`을 깨뜨리지 않는가

## 조건

| 항목 | 값 |
| --- | --- |
| 환경 | macOS arm64, Colima 0.10.3(`vmType: vz`, `mountType: virtiofs`, `mounts: []`), Docker 29.5.2, Compose 프로젝트 `aiops`, 2026-12-10 Docker 상태 삭제 뒤 재구축한 스택 |
| 백업 위치 | 호스트 `~/.local/state/aiops/backups`(기본 `AIOPS_BACKUP_DIR`) |
| 실데이터 | `postgres`: chat·orchestrator·usage(재기동 직후 최소 상태). `intelligence-db`: DB `intelligence` 63 MB, table 925, 행 3,380 (IntelligenceRecovery 복원분) |
| 시험 서버 | `aiops-backuptest-*` 컨테이너·전용 볼륨·네트워크(실제 `aiops-*` 자원과 분리), 스키마 2개·table 3개(행 50,000·1,234·7) |
| 반복 횟수 | 실데이터 백업·복원 각 1회(빈 상태 선행 1회 포함 2회), 생존 시험 1회(실패 1회 후 수정·재실행). 표본이 작아 시간 변동은 미측정 |
| LLM·장애 주입 | 미사용 |

## 결과

### 호스트 보관 (실데이터)

| 항목 | 결과 |
| --- | --- |
| 홈 디렉터리 마운트 | `virtiofs (rw,relatime)` |
| 백업 컨테이너 마운트 | `bind ~/.local/state/aiops/backups -> /backups rw`. 이름 있는 백업 볼륨 0개 |
| 호스트 권한 | 디렉터리 `drwx------`, 파일 `-rw-------`, 소유자 호스트 사용자 |
| `make backup-now` | 2.097 s(두 컨테이너 기동 포함). `postgres/<시각>/`에 chat 21,406 B·orchestrator 19,490 B·usage 12,440 B, `intelligence-db/<시각>/`에 intelligence 2,911,508 B |
| 암호화 | 호스트 파일 머리말 `age-encryption.org/v1`(평문 dump 0건) |
| exporter | `up=1`, set별 `age_seconds` 2계열, `size_bytes{set,database}` 4계열, `off_vm_disk{fstype="virtiofs"}=1` |

### 복원 검증 (실데이터, 임시 DB)

| set | DB | table 원본=복원 | 행 원본=복원 | 불일치 table | 복원 시간 |
| --- | --- | --- | --- | --- | --- |
| postgres | chat | 7=7 | 8=8 | 0 | 0.078 s |
| intelligence-db | intelligence | 925=925 | 3,380=3,380 | 0 | 2.149 s |

`make backup-restore-check STRICT=1` 총 4.425 s, 두 서비스 모두 `ok=true`. 임시 DB는 종료 시 삭제, 실제 DB 덮어쓰기 0건.

### Docker 상태 삭제 생존 시험 (`wipe-drill.sh`)

| 단계 | 결과 |
| --- | --- |
| 적재 | `exp_a.events` 50,000, `exp_b.runs` 1,234, `public.notes` 7 |
| 백업 | 0.493 s, 호스트 파일 1,099,160 B, 호스트 sha256 = manifest sha256 |
| 삭제 | 시험 서버 컨테이너와 전용 볼륨 삭제. 남은 시험 컨테이너 0개·볼륨 0개, 호스트 파일 존재 `true` |
| 복원 | 새 컨테이너·새 볼륨에 호스트 파일만으로 복원 0.309 s |
| 비교 | 3 table 행 수 일치 |

### 알림 규칙

- 사용량 보고는 읽기 전용 `make backup-usage KEEP=28`로 확인하며 삭제 0건
- 시험: `uv run --project experiments pytest experiments/tests/test_backup_usage_report.py -q`

| 확인 | 결과 |
| --- | --- |
| 규칙 파일 변경 | 0건. `promtool check rules` 19개 성공 |
| 단위 시험(`promtool test rules`) | `set="intelligence-db"` last_success 0 → `PostgresBackupMissing` 발화. 600분 경과 → `PostgresBackupStale`이 두 set 모두 발화. SUCCESS |
| 실시간 | 현재 `ALERTS{alertname=~"PostgresBackup.*"}` 0건 |

### 시험 중 발견한 결함 (수정 완료)

| 결함 | 증상 | 수정 |
| --- | --- | --- |
| 복호화 검증 SIGPIPE | `age -d \| pg_restore -l`이 약 1 MB dump에서 백업 실패(`pg_restore -l`이 목차만 읽고 종료, `pipefail`). 빈 DB(1 KB)에서는 재현되지 않아 첫 시험을 통과 | 나머지를 `cat >/dev/null`로 비운 뒤 종료 코드 전달. 재실행 통과 |
| 기반 이미지 표류 | `postgres:17-alpine`이 Alpine 3.25(age 1.4.0)로 이동해 `age=1.2.1-r10` 설치 실패 | `postgres:17-alpine3.25` + `age=1.4.0-r0`. 부동 태그 의존 제거 |

### 호스트 사용량 보고 (`make backup-usage`, 읽기 전용)

| set | 백업 수 | 바이트 | 가장 오래된 | 최신 |
| --- | --- | --- | --- | --- |
| intelligence-db | 7 | 14,562,277 | 20261210T065123Z | 20261210T080713Z |
| postgres | 7 | 1,853,713 | 20261210T065125Z | 20261210T080712Z |
| 합계 | 14 | 16,415,990 | - | - |

- 백업 루트 파일 시스템: 사용 243,572,148 KiB, 가용 206,350,328 KiB, 사용률 55%
- 정리 후보(set별 최신 28개 보존 기준): 0건. `KEEP=5`로 조회하면 후보 4건·62,468 바이트(목록만 출력, 삭제 0건). 보존 수 28은 가정값
- 원시 결과: `docs/evidence/2026-12-10/off-disk-backups/backup-usage.txt`. 단위 시험: `experiments/tests/test_backup_usage_report.py`(임시 디렉터리 3건)
- 한계: 1회 시점 값. 증가율·용량 소진 시점 미측정

## 해석

- 호스트 bind mount만으로 요구한 생존 성질을 만족: Docker 컨테이너·볼륨 삭제와 백업 파일이 독립이고, 호스트 파일만으로 새 서버에 복원해 행 수가 일치
- 파일 소유·권한은 virtiofs가 호스트 사용자로 매핑해 별도 변환 불필요
- intelligence-db 백업은 2.9 MB·manifest 시각 기준 1초 이내로 기존 주기(6시간)에 부담 0(63 MB 원본 기준)
- 기존 알림 규칙은 `set` 라벨로 set별 평가되어 수정 불필요
- 예상 밖: 빈 DB로 먼저 통과한 시험이 대용량에서 실패하는 결함을 가린 사례. 복원 검증은 실제 크기 데이터로 수행 필요

## 한계와 위협 요인

- 호스트 디스크 손실·개인 키 분실 대응 미검증. 독립 목적지 사본 존재 여부와 별도 보관 키 회수·복원 미확인(ADR-0075 §남은 한계)
- 실제 `aiops` 데이터에 Docker 상태 삭제를 재현 0건(파괴적, 시험 서버로 대체). 이번 사고 후에는 호스트 파일이 삭제와 독립이라는 점만 관찰 가능
- 반복 1회라 시간 변동·신뢰구간 미측정
- postgres 실데이터는 재기동 직후 최소 상태라 대용량 검증은 intelligence-db 한정
- 행 수 불일치는 정지 구간에서만 0. 서비스가 쓰는 중 비교하면 원본 변경으로 불일치 가능(기본 보고만, `STRICT=1`은 실패)
- 알림 발송 경로(Alertmanager→수신)는 이번 변경 범위 밖이라 시험 0건

## 원시 데이터

- `docs/evidence/2026-12-10/off-disk-backups/backup-now.txt`, `backup-restore-check.txt`: 실데이터 백업·복원 검증 출력과 시간
- `docs/evidence/2026-12-10/off-disk-backups/backup-now-empty-stack.txt`, `restore-check-empty-stack.txt`: 재기동 직후 빈 상태 선행 실행
- `docs/evidence/2026-12-10/off-disk-backups/backup-usage.txt`: 사용량 보고 출력
- `docs/evidence/2026-12-10/off-disk-backups/host-listing.txt`: 호스트 백업 파일 목록·권한
- `docs/evidence/2026-12-10/off-disk-backups/environment-checks.txt`: virtiofs 마운트, 컨테이너 마운트, 단위 시험·compose·shellcheck 결과
- `docs/evidence/2026-12-10/off-disk-backups/wipe-drill-out/`: `drill.log`, `result.json`, `rows-before.txt`, `rows-after.txt`
- `docs/evidence/2026-12-10/off-disk-backups/prometheus-queries.txt`: Prometheus 질의 결과
- `docs/evidence/2026-12-10/off-disk-backups/backup-alert-per-set.test.yml`, `backup-alert-per-set.out`: 규칙 단위 시험
- 사고 배경: `docs/evidence/2026-12-10/docker-wipe/`

## 재현 명령

```bash
# 스택 기동 후 (make up)
make backup-now
make backup-restore-check STRICT=1
ls -l ~/.local/state/aiops/backups/*/*

# Docker 상태 삭제 생존 시험 (시험용 aiops-backuptest-* 자원만 생성·삭제)
bash docs/evidence/2026-12-10/off-disk-backups/wipe-drill.sh /tmp/wipe-drill-out

# 알림 규칙
docker run --rm --entrypoint promtool -v $PWD/infra/prometheus:/p prom/prometheus:v3.16.0 check rules /p/rules/target-system.yml
docker run --rm --entrypoint promtool -v $PWD/infra/prometheus:/p -v $PWD/docs/evidence/2026-12-10/off-disk-backups:/t prom/prometheus:v3.16.0 test rules /t/backup-alert-per-set.test.yml

# exporter 시험·구성 검사
uv run --project experiments pytest experiments/tests/test_backup_status_exporter.py experiments/tests/test_backup_status_exporter_sets.py -q
docker compose -p aiops -f infra/compose.yaml config -q
shellcheck infra/postgres/backup/*.sh docs/evidence/2026-12-10/off-disk-backups/wipe-drill.sh
```
