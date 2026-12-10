# Colima 호스트 운영 지침

Docker 호스트(Colima VM)의 기동 방식, 용량 산정, 점검, 중단 후 복구 순서. 근거: ADR-0074, EXP-0099. 호스트 변경(VM 재기동, 메모리 변경)은 같은 VM을 쓰는 다른 스택(`money-*`, `atlas-*`, `buildx_buildkit_pax-deploy0`)을 함께 중단하므로 사용자 승인 뒤 실행 (AGENTS.md R10).

## 현재 구성 (2026-12-09 19:40 KST 실측)

| 항목 | 값 | 확인 명령 |
| --- | --- | --- |
| 호스트 | macOS arm64, 물리 메모리 18 GiB (`hw.memsize` 19,327,352,832) | `sysctl hw.memsize` |
| VM | Colima 0.10.3, vz(Virtualization.Framework), virtiofs, CPU 10개, 메모리 13 GiB, 디스크 60 GiB | `colima list`, `~/.colima/default/colima.yaml` |
| Docker 인식 메모리 | `MemTotal` 13,568,761,856 | `docker info --format '{{.MemTotal}}'` |
| 구동 방식 | `brew services start colima` (launchd 라벨 `sh.brew.colima`, 호스트 에이전트 부모 PID 1) | `brew services list`, `ps -eo pid,ppid,sess,command \| grep hostagent` |
| `aiops` 컨테이너 | 31개 전부 `mem_limit` 지정, 한도 합계 14,400 MiB | `docs/evidence/2026-12-09/host-stability/capacity-model.txt` |

## 기동 방식

| 규칙 | 근거 |
| --- | --- |
| VM은 `brew services start colima`(launchd)로 기동 | 2026-12-09 VM 강제 종료 4회 중 확인 가능한 3회에서, 호스트 에이전트(`limactl hostagent`)가 에이전트 도구 세션(`colima start` 직접 실행)에서 시작되어 그 세션 종료 7~11분 뒤 사라짐 (상관, 메커니즘 미확인: ADR-0074 §원인). launchd 관리 하에서는 부모가 PID 1이고 세션이 분리 |
| 에이전트 도구 세션에서 `colima start`·`limactl start` 직접 실행 금지 | 위 행과 동일 근거. 불가피하면 `nohup`이 아니라 launchd 경유 |
| 크기 변경은 `colima.yaml`(또는 `colima start` 인자)로, VM 정지 후 시작할 때 적용 | CPU·메모리 변경은 VM 재기동을 수반(Colima README `colima start --cpu 4 --memory 8`). 같은 VM의 다른 스택이 함께 중단 |

### 크기 변경 명령 (실행 금지: 문서화 한정)

```bash
# 사용자 승인 후. 같은 VM의 다른 스택이 함께 중단됨
brew services stop colima
colima stop            # 이미 정지면 생략
colima start --cpu 10 --memory 13 --disk 60 --vm-type vz --mount-type virtiofs
colima stop && brew services start colima   # launchd 관리로 전환
```

## 용량 산정

| 규칙 | 값 | 상태 |
| --- | --- | --- |
| 컨테이너별 한도 | 실측 working set 최대 × 1.5 이상의 다음 단계 (ADR-0071) | 적용 중 |
| 한도 합계 / VM 메모리 | 1.25 이하를 목표. 현재 14,400 / 13,312 = 1.08 | 목표(가정). 초과 시 한도 낮추기보다 VM 메모리 또는 동거 스택 정리를 먼저 검토 |
| 실측 working set 최대의 합 + 동거 스택 + page cache 하한 | VM 메모리의 85% 이하 | 목표(가정). `aiops` 최대 합 약 6.0 GiB (EXP-0096) |
| 호스트 여유 | VM 메모리 + 호스트 앱이 물리 메모리를 넘지 않아야 함 | 현재 swap 5,674 / 6,144 MiB 사용 (19:41 KST `capacity-model.txt`). 메모리 상향은 호스트 swap을 키워 역효과 가능 |

판단: VM 메모리를 13 GiB에서 더 올리는 안과 `mem_reservation` 지정은 근거 없음.

| 안 | 판단 |
| --- | --- |
| VM 메모리 상향(예: 16 GiB) | 기각. 호스트 물리 18 GiB 중 호스트 앱·VM 프로세스(RSS 2,256 MiB)가 이미 swap 5.7 GiB를 사용. VM 중단 원인의 메모리 부족 입증 0건(ADR-0074 §측정 근거) |
| `mem_reservation` | 기각. 소프트 한도라 VM 단위 중단을 막지 못하고, 게스트 전역 OOM은 이번 기록에서 0건 |
| 한도 하향 | 보류. VM 13 GiB 기준 합계 1.08배로 초과 구독 아님. VM을 8 GiB로 되돌리면 1.8배 이상이므로 그때 재산정 |

## 점검 명령

```bash
colima list                                    # 상태·CPU·메모리
docker info --format '{{.MemTotal}} {{.NCPU}}'
colima ssh -- bash -c 'free -m; cat /proc/pressure/memory; uptime'   # some/full avg300 > 5 이면 메모리 압박
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}'        # 컨테이너 사용량
docker compose -p aiops -f infra/compose.yaml config -q && docker inspect $(docker ps -aq --filter label=com.docker.compose.project=aiops) --format '{{.HostConfig.Memory}}' | paste -sd+ - | bc   # 한도 합계(바이트)
sysctl vm.swapusage                            # 호스트 swap
```

OOM 직접 증거는 VM 안의 커널 로그(영구 저널 보존): `colima ssh -- sudo journalctl -b -1 -k | grep -E "oom-kill|Out of memory"`. `constraint=CONSTRAINT_MEMCG`는 컨테이너 한도 초과(컨테이너 단위), `CONSTRAINT_NONE`은 게스트 전체 부족.

VM 중단 흔적 확인:

| 확인 | 명령 | 해석 |
| --- | --- | --- |
| 부팅 이력 | `colima ssh -- journalctl --list-boots` | 마지막 항목 종료 시각이 중단 시각 하한 |
| 종료 기록 | `colima ssh -- last -x reboot shutdown` | `shutdown` 줄 없이 `reboot`가 이어지면 비정상 종료 |
| 호스트 측 종료 | `log show --start <시각> --end <시각> --predicate 'eventMessage CONTAINS "Virtualization.VirtualMachine"'` | `service state: SIGTERMed`·`removing active service` 시각 |
| 호스트 절전 | `pmset -g log \| grep -E ' (Sleep\|Wake) '` | 덮개 닫힘(Clamshell Sleep) 구간에는 VM이 일시 정지 |

## 중단 후 복구 순서

| 순서 | 작업 | 기준 |
| --- | --- | --- |
| 1 | `colima list`로 상태 확인 | `Stopped`이면 2, `Running`이면 4 |
| 2 | `brew services start colima` (launchd 경유) | 이미 `started`인데 VM만 죽은 경우 `brew services restart colima`는 사용자 승인 뒤 실행 |
| 3 | `docker ps`가 응답할 때까지 대기(약 20~60초) | `docker.sock` 응답 |
| 4 | `restart: unless-stopped` 컨테이너 자동 기동 확인 | 2026-12-09 19:38 기동: `aiops` 30개(Alloy 제외)가 호스트 에이전트 시작 16초 뒤 0.28초 안에 일제히 시작(`restart-recovery-launchd-boot.txt`). healthcheck 보유 26개 `healthy`까지 약 1분 |
| 5 | `docker ps -a --filter label=com.docker.compose.project=aiops`에서 `Exited`가 있으면 `make up` | 31개 전부 `Up` 확인 |
| 6 | cAdvisor 이름 확인: `curl -s 127.0.0.1:12345/api/v0/component/prometheus.exporter.cadvisor.docker/metrics \| grep -c 'name="aiops-'` | 약 31 이상. 0이면 ADR-0074 점검. 과거 우회(`docker restart aiops-alloy-1`)는 무작위 재추첨일 뿐이라 폐기 |
| 7 | 하드 종료 후 잔여물 점검: `docker system df`가 `rw layer snapshot not found for container <id>`로 실패하면 해당 컨테이너가 하드 종료로 손상된 것 | 대상 컨테이너가 `aiops` 소속이 아니면 소유자 확인 후 `docker rm`. 2026-12-09 `epic_vaughan`(타 스택) 1건 관측, 미조치 |

## 관측된 한계

- 호스트 중단 메커니즘은 상관만 확인, 직접 증거(종료 신호 송신 주체) 0건. 확인 방법: launchd 관리 구동 후 장시간 생존 여부(ADR-0074 §도입 결과의 생존 기록)
- 도구 세션 종료 시 호스트 에이전트가 함께 종료된다는 가설은 입증 전. 다른 원인(호스트 메모리 압박에 따른 프로세스 종료)은 통합 로그에서 증거가 발견되지 않았으나 배제는 아님

## DB 백업 보관과 Docker 상태 삭제 후 복구

근거: ADR-0075, EXP-0101. 2026-12-10 Docker 상태 전체 삭제(`docs/evidence/2026-12-10/docker-wipe/`)에서 백업 볼륨도 같은 VM 디스크라 함께 사라진 사고의 후속.

| 항목 | 내용 |
| --- | --- |
| 백업 위치 | 호스트 디렉터리 `${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}` (virtiofs bind mount, 권한 700). Docker 볼륨·VM 디스크 밖 |
| 구성 | `postgres/<UTC 시각>/`(chat·orchestrator·usage)와 `intelligence-db/<UTC 시각>/`(DB `intelligence` 전체, 실험 스키마 포함). 각 디렉터리에 `*.dump.age`와 `manifest.json` |
| 주기·보관 | 6시간 주기, age 암호화, 자동 삭제 중단. 삭제는 사용자 승인 뒤 수동 수행 |
| 수동 백업 | `make backup-now` |
| 복원 검증 | `make backup-restore-check` (임시 DB로 복원 후 table·행 수 비교, 실제 DB 덮어쓰기 0건) |
| 위치 변경 | `AIOPS_BACKUP_DIR=<절대 경로>` (Make·compose 공통). 저장소 안이면 `/.aiops-backups/` 또는 `/backups/`만 git 제외 |
| 상태 지표 | `aiops_postgres_backup_*{set=...}`, `aiops_postgres_backup_off_vm_disk`, 백업 파일 시스템 가용·전체 용량 |

가용 용량 20% 미만이 10분 지속되면 `PostgresBackupFilesystemSpaceLow` 경고. 임계값은 운영 목표이며 용량 소진 예방 보장이나 실측 결과 아님. 용량 지표 누락 또는 전체 용량 0은 `PostgresBackupFilesystemMetricsMissing` 경고. 자동 삭제 없이 용량 확보와 사용자 승인 뒤 수동 삭제 검토.

Docker 상태 삭제 후 복구는 실제 DB 변경 작업이므로 사용자 승인 필수. 아래 실 DB 복원 절차는 미검증이며, 임시 DB 복원 검증과 별개. `postgres` set은 아래 명령으로 복원한 객체가 복원 실행자 소유가 되므로 서비스 계정의 소유권·쓰기 권한 복구 계획과 검증 없이는 실행 중단.

### 선행 조건과 중단 기준

| 항목 | 확인·중단 기준 |
| --- | --- |
| 대상과 격리 | 로컬 `aiops` 스택과 복원 대상 DB 확인. 애플리케이션·실험기·정기 백업의 쓰기 중지와 사용자 승인 없이는 중단 |
| 백업 선택 | 각 set의 완료된 시각 디렉터리와 `manifest.json`, 필요한 모든 `*.dump.age` 확인. set별 시각은 독립적이며 DB 간 단일 시점 스냅샷 아님. 파일 누락·해시 불일치 시 중단 |
| 개인 키 | 호스트 `~/.aiops/age.key` 또는 별도 보관 장소에서 안전하게 회수한 원본 키. 선택한 모든 파일의 복호화 실패 시 중단. 개인 키 재생성으로 기존 백업 복호화 불가 |
| 도구·서버 | 호스트 `age`, `shasum`, `jq`, Docker Compose 필요. `postgres`·`intelligence-db` healthy와 대상 DB 존재 확인. 접속 실패 시 중단 |
| 대상 DB | 아래 명령은 신규 빈 DB 전용. 기존 데이터가 있거나 빈 DB 여부가 불확실하면 중단; `--clean` 사용 금지. `postgres` set의 복원 실행자는 서비스 계정이 아니므로 객체 소유권·쓰기 권한 복구 계획이 없으면 중단 |
| 검증 범위 | `make backup-restore-check STRICT=1`은 각 set의 최신 백업 중 `chat`·`intelligence`만 임시 DB로 복원해 현재 원본과 비교. 재해 후 빈 원본과 비교한 결과는 백업 유효성 판정 기준 아님. `orchestrator`·`usage`와 선택한 과거 백업은 별도 검증 필요 |

1. 사용자 승인 뒤 쓰기 주체를 중지하고, 다른 스택 영향과 백업 파일 보존 여부 확인. 빈 DB 서버만 기동:

   ```bash
   docker compose -p aiops -f infra/compose.yaml up -d postgres intelligence-db
   docker compose -p aiops -f infra/compose.yaml ps postgres intelligence-db
   ```

2. 호스트에서 복원할 각 set의 시각과 키 경로를 명시. 아래 변수는 예시이며 실제 완료 디렉터리와 회수한 키 경로로 교체. 호스트 디스크가 살아 있고 원본 키를 사용할 때만 기본 경로 사용:

   ```bash
   export BACKUP_ROOT="${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}"
   export PG_SET="$BACKUP_ROOT/postgres/<UTC-시각>"
   export INTEL_SET="$BACKUP_ROOT/intelligence-db/<UTC-시각>"
   export RECOVERY_IDENTITY="$HOME/.aiops/age.key"
   test -r "$RECOVERY_IDENTITY"
   ```

3. 신뢰 가능한 원본 manifest와 각 DB 이름·파일명·SHA-256을 대조하고 모든 파일 복호화 확인. manifest와 암호문이 함께 변조되면 해시 대조만으로 탐지 불가. 하나라도 실패하면 복원 중단:

   ```bash
   set -euo pipefail
   for entry in "postgres:$PG_SET:chat" "postgres:$PG_SET:orchestrator" \
                "postgres:$PG_SET:usage" "intelligence-db:$INTEL_SET:intelligence"; do
     IFS=: read -r set_name dir db <<< "$entry"
     test "$(jq -r '.set' "$dir/manifest.json")" = "$set_name"
     expected="$(jq -er --arg db "$db" \
       '.databases | map(select(.database == $db and .file == ($db + ".dump.age"))) | if length == 1 then .[0].sha256 else error("manifest entry") end' "$dir/manifest.json")"
     test "$(shasum -a 256 "$dir/$db.dump.age" | awk '{print $1}')" = "$expected"
     age -d -i "$RECOVERY_IDENTITY" "$dir/$db.dump.age" > /dev/null
   done
   ```

4. DB별 사용자 테이블·뷰·시퀀스와 비시스템 스키마를 점검하고, 기존 데이터 또는 초기화 객체와 dump 충돌 가능성이 있으면 중단. `public` 자체와 확장 소유 객체는 제외하므로 결과 0건만으로 완전한 빈 DB 여부 확인 불가:

   ```bash
   set -euo pipefail
   for db in chat orchestrator usage; do
     docker compose -p aiops -f infra/compose.yaml exec -T postgres \
       psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}" -d "$db" -c "SELECT n.nspname, c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f') AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e'); SELECT nspname FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema','public') AND nspname NOT LIKE 'pg_toast%';"
   done
   docker compose -p aiops -f infra/compose.yaml exec -T intelligence-db \
     psql -v ON_ERROR_STOP=1 -U intelligence -d intelligence -c "SELECT n.nspname, c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f') AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e'); SELECT nspname FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema','public') AND nspname NOT LIKE 'pg_toast%';"
   ```

5. 승인된 빈 대상에만 실행. 호스트 `age`가 복호화하고 각 DB 서버 컨테이너의 `pg_restore`에 전달. 오류 발생 시 즉시 중단하고 DB별 성공 여부 확인. `postgres` set의 소유권·쓰기 권한은 별도 복구 필요:

   ```bash
   set -euo pipefail
   for db in chat orchestrator usage; do
     age -d -i "$RECOVERY_IDENTITY" "$PG_SET/$db.dump.age" |
       docker compose -p aiops -f infra/compose.yaml exec -T postgres \
         pg_restore -U "${POSTGRES_USER:-postgres}" -d "$db" --no-owner --no-privileges --single-transaction --exit-on-error
   done
   age -d -i "$RECOVERY_IDENTITY" "$INTEL_SET/intelligence.dump.age" |
     docker compose -p aiops -f infra/compose.yaml exec -T intelligence-db \
       pg_restore -U intelligence -d intelligence --no-owner --no-privileges --single-transaction --exit-on-error
   ```

6. intelligence 복원 뒤 기존 스키마·표의 reader 권한과 향후 객체의 기본 권한 재부여. 스크립트는 컨테이너의 `INTELLIGENCE_READER_PASSWORD`로 역할 비밀번호도 설정하므로 API 설정과 일치 확인:

   ```bash
   docker compose -p aiops -f infra/compose.yaml exec -T intelligence-db sh /intelligence-db/provision-reader.sh
   ```

7. DB별 표·행과 애플리케이션 조회를 백업 시점의 독립 기록과 대조. 기준 부재 또는 불일치 시 서비스 재개·복원 성공 판정 보류. 서비스 계정으로 조회뿐 아니라 쓰기와 필요한 마이그레이션 권한도 검증. 역할·GRANT는 dump에 없으므로 intelligence 외 필요한 권한도 별도 확인. 호스트 디스크 손실 등 한계는 ADR-0075 §남은 한계 참조.
