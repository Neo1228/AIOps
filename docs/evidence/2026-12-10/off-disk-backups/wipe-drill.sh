#!/usr/bin/env bash
# 호스트 백업의 Docker 상태 삭제 생존 시험 (ADR-0075, EXP-0101).
# 실제 데이터에 손대지 않는다: 시험용 `aiops-backuptest-*` 컨테이너·볼륨·네트워크만 만들고 지운다.
#   1 시험 서버(전용 볼륨) 생성·데이터 적재  2 호스트 디렉터리로 암호화 백업
#   3 서버 컨테이너와 볼륨 삭제(Docker 상태 삭제 모사)  4 새 서버에 호스트 파일만으로 복원  5 행 수 비교
# 사용: wipe-drill.sh [출력 디렉터리]   환경: BACKUP_IMAGE(기본 aiops-postgres-backup), AIOPS_BACKUPTEST_DIR
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
out="${1:-$(dirname "${BASH_SOURCE[0]}")/wipe-drill-out}"
host_dir="${AIOPS_BACKUPTEST_DIR:-${HOME}/.local/state/aiops/backups-drill}"
image="${BACKUP_IMAGE:-aiops-postgres-backup}"
key="${HOME}/.aiops/age.key"
public_key="$(grep 'public key' "$key" | awk '{print $NF}')"
net=aiops-backuptest-net
src=aiops-backuptest-src
dst=aiops-backuptest-dst
vol_src=aiops-backuptest-src-data
vol_dst=aiops-backuptest-dst-data
mkdir -p "$out"

row_count_sql="SELECT n.nspname||'.'||c.relname||'='||(xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', n.nspname, c.relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1"

now() { echo "$EPOCHREALTIME" | tr ',' '.'; }
elapsed() { awk -v s="$1" -v e="$(now)" 'BEGIN { printf "%.3f", e - s }'; }
log() { echo "[$(date -u +%H:%M:%S)] $*" | tee -a "$out/drill.log"; }

cleanup() {
  docker rm -f "$src" "$dst" >/dev/null 2>&1 || true
  docker volume rm "$vol_src" "$vol_dst" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  rm -rf "$host_dir"
}
trap cleanup EXIT
cleanup
: >"$out/drill.log"

start_server() { # name volume
  docker run -d --name "$1" --network "$net" -e POSTGRES_PASSWORD=drill -v "$2:/var/lib/postgresql/data" \
    postgres:17-alpine >/dev/null
  until docker exec "$1" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done
  sleep 2 # 초기화 임시 서버 종료 뒤 본 서버 대기
  until docker exec "$1" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done
}
psql_in() { docker exec -e PGPASSWORD=drill "$1" psql -h 127.0.0.1 -U postgres -d "$2" -v ON_ERROR_STOP=1 -tAc "$3"; }

docker network create "$net" >/dev/null
docker volume create "$vol_src" >/dev/null
log "1 시험 서버 기동·적재 ($src, 볼륨 $vol_src)"
start_server "$src" "$vol_src"
psql_in "$src" postgres "CREATE DATABASE drill" >/dev/null
psql_in "$src" drill "CREATE SCHEMA exp_a; CREATE SCHEMA exp_b;
  CREATE TABLE exp_a.events AS SELECT g AS id, md5(g::text) AS payload FROM generate_series(1,50000) g;
  CREATE TABLE exp_b.runs AS SELECT g AS id, now() AS at FROM generate_series(1,1234) g;
  CREATE TABLE public.notes AS SELECT g AS id FROM generate_series(1,7) g" >/dev/null
psql_in "$src" drill "$row_count_sql" >"$out/rows-before.txt"
log "적재 행 수: $(tr '\n' ' ' <"$out/rows-before.txt")"

log "2 호스트 디렉터리($host_dir)로 암호화 백업"
t0="$(now)"
docker run --rm --network "$net" --entrypoint /scripts/backup.sh \
  -v "$host_dir:/backups" -v "$repo/infra/postgres/backup:/scripts:ro" -v "$key:/keys/age.key:ro" \
  -e PGHOST="$src" -e PGUSER=postgres -e PGPASSWORD=drill -e BACKUP_DATABASES=drill -e BACKUP_SET=drill \
  -e AGE_PUBLIC_KEY="$public_key" "$image" | tee -a "$out/drill.log"
backup_seconds="$(elapsed "$t0")"
log "백업 ${backup_seconds}초"
find "$host_dir" -ls | tee -a "$out/drill.log"
host_files=("$host_dir"/drill/2*/drill.dump.age)
host_file="${host_files[-1]}"
host_sha="$(shasum -a 256 "$host_file" | awk '{print $1}')"
manifest_sha="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['databases'][0]['sha256'])" "$(dirname "$host_file")/manifest.json")"
log "호스트 파일 sha256=$host_sha manifest=$manifest_sha 일치=$([[ "$host_sha" == "$manifest_sha" ]] && echo true || echo false)"
head -c 40 "$host_file" | strings | head -1 | tee -a "$out/drill.log" # age 헤더: 평문 아님

log "3 Docker 상태 삭제 모사: 서버 컨테이너와 볼륨 삭제"
docker rm -f "$src" >/dev/null
docker volume rm "$vol_src" >/dev/null
log "남은 시험 컨테이너·볼륨: $(docker ps -a --filter name=aiops-backuptest --format '{{.Names}}' | wc -l | tr -d ' ')개, $(docker volume ls -q --filter name=aiops-backuptest | wc -l | tr -d ' ')개"
log "호스트 백업 파일 존재: $(test -f "$host_file" && echo true || echo false)"

log "4 새 서버($dst, 새 볼륨 $vol_dst)에 호스트 파일만으로 복원"
docker volume create "$vol_dst" >/dev/null
start_server "$dst" "$vol_dst"
psql_in "$dst" postgres "CREATE DATABASE drill" >/dev/null
t1="$(now)"
docker run --rm --network "$net" --entrypoint bash \
  -v "$host_dir:/backups:ro" -v "$key:/keys/age.key:ro" -e PGPASSWORD=drill \
  "$image" -c "age -d -i /keys/age.key /backups/drill/$(basename "$(dirname "$host_file")")/drill.dump.age | pg_restore -h $dst -U postgres --no-owner --no-privileges -d drill"
restore_seconds="$(elapsed "$t1")"
psql_in "$dst" drill "$row_count_sql" >"$out/rows-after.txt"
log "복원 ${restore_seconds}초. 복원 행 수: $(tr '\n' ' ' <"$out/rows-after.txt")"
if diff -q "$out/rows-before.txt" "$out/rows-after.txt" >/dev/null; then
  log "5 행 수 비교: 일치 ($(wc -l <"$out/rows-after.txt" | tr -d ' ') table)"
  verdict=true
else
  log "5 행 수 비교: 불일치"
  diff "$out/rows-before.txt" "$out/rows-after.txt" | tee -a "$out/drill.log" || true
  verdict=false
fi
printf '{"ok":%s,"backup_seconds":%s,"restore_seconds":%s,"host_file_bytes":%s,"host_sha256":"%s"}\n' \
  "$verdict" "$backup_seconds" "$restore_seconds" "$(wc -c <"$host_file" | tr -d ' ')" "$host_sha" | tee "$out/result.json"
[[ "$verdict" == true ]]
