#!/usr/bin/env bash
# Alloy만 N회 재생성하고 cAdvisor 라벨 상태를 120초 동안 5초 간격으로 기록.
# 사용: alloy-recreate-probe.sh <label> <runs> <out-dir> [window-seconds=120]
# 열: run t_s alloy_http name_aiops(컨테이너 이름) name_id(64자리 hex) name_empty total prom_aiops
set -u
LABEL=$1; RUNS=$2; OUT=$3; WIN=${4:-120}
cd "$(git rev-parse --show-toplevel)" || exit 1
mkdir -p "$OUT"
TSV="$OUT/$LABEL-timeline.tsv"
printf 'run\tt_s\talloy_http\tname_aiops\tname_id\tname_empty\ttotal\tprom_aiops\n' > "$TSV"
M=http://127.0.0.1:12345/api/v0/component/prometheus.exporter.cadvisor.docker/metrics
for run in $(seq 1 "$RUNS"); do
  docker compose -p aiops -f infra/compose.yaml up -d --force-recreate --no-deps alloy >/dev/null 2>&1
  t0=$(date +%s)
  echo "run $run recreated $(date -u +%FT%TZ) started=$(docker inspect aiops-alloy-1 --format '{{.State.StartedAt}}')" >> "$OUT/$LABEL-runs.log"
  for t in $(seq 0 5 "$WIN"); do
    now=$(( $(date +%s) - t0 )); [ "$now" -lt "$t" ] && sleep $(( t - now ))
    body=$(curl -s -m 4 "$M" 2>/dev/null | grep '^container_memory_working_set_bytes{' || true)
    if [ -z "$body" ]; then http=0; a=0; i=0; e=0; tot=0; else
      http=1
      a=$(printf '%s\n' "$body" | grep -c 'name="aiops-')
      i=$(printf '%s\n' "$body" | grep -cE 'name="[0-9a-f]{64}"')
      e=$(printf '%s\n' "$body" | grep -c 'name=""')
      tot=$(printf '%s\n' "$body" | wc -l | tr -d ' ')
    fi
    p=$(curl -s -m 4 'http://127.0.0.1:19090/api/v1/query' --data-urlencode 'query=count(container_memory_working_set_bytes{job="cadvisor",name=~"aiops-.+"})' | python3 -c 'import sys,json;r=json.load(sys.stdin)["data"]["result"];print(r[0]["value"][1] if r else 0)' 2>/dev/null || echo NA)
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$run" "$t" "$http" "$a" "$i" "$e" "$tot" "$p" >> "$TSV"
    if [ "$t" = 30 ] || [ "$t" = "$WIN" ]; then
      printf '%s\n' "$body" | cut -c1-260 | head -6 > "$OUT/$LABEL-run$run-t$t-sample.txt"
    fi
  done
  docker logs aiops-alloy-1 2>&1 | grep -E 'Registration of the|Failed to create|level=error' | grep -v 'loki.write' | cut -c1-300 > "$OUT/$LABEL-run$run-alloy-log.txt"
done
