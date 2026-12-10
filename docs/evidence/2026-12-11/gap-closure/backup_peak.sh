#!/usr/bin/env bash
# EXP-0106: backup.sh와 같은 1회성 컨테이너(`compose run`, 한도 128m)를 실행하고 종료 직전 cgroup memory.peak(정확한 최고치)를 출력.
# 사용 (저장소 루트): docs/evidence/2026-12-11/gap-closure/backup_peak.sh <서비스> <횟수>
set -uo pipefail
service="$1"; runs="${2:-3}"
for i in $(seq 1 "$runs"); do
  AIOPS_BACKUP_DIR="${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}" \
  docker compose -f infra/compose.yaml run --rm --entrypoint sh "$service" -c \
    '/scripts/backup.sh >/dev/null 2>&1; rc=$?; echo "RESULT service='"$service"' run='"$i"' exit=$rc memory_peak_bytes=$(cat /sys/fs/cgroup/memory.peak) memory_max=$(cat /sys/fs/cgroup/memory.max)"; exit $rc' \
    2>&1 | grep '^RESULT'
done
