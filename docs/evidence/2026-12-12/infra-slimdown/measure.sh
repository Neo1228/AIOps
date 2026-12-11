#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2086,SC2164,SC2034,SC2155
# 인프라 슬림화 전후 측정. 사용: measure.sh <label> (before|after). 출력: docs/evidence/2026-12-12/infra-slimdown/<label>/
# 읽기 전용 + 스모크 3종(chat 메시지 1건, redis 멱등, alert-smoke). 장애 주입 없음.
set -u
LABEL=${1:?label}
ROOT=$(cd "$(dirname "$0")/../../../.." && pwd)
OUT="$ROOT/docs/evidence/2026-12-12/infra-slimdown/$LABEL"
mkdir -p "$OUT"
cd "$ROOT"

# 1. 컨테이너 수·한도 (compose 프로젝트 aiops)
ids=$(docker ps -q --filter label=com.docker.compose.project=aiops)
docker inspect $ids --format '{{.Name}}	{{.HostConfig.Memory}}	{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' | sed 's#^/##' | sort > "$OUT/containers-limits.tsv"
awk -F'\t' '{n++; s+=$2} END {printf "containers=%d\nsum_mem_limit_bytes=%d\nsum_mem_limit_mib=%.1f\n", n, s, s/1048576}' "$OUT/containers-limits.tsv" > "$OUT/summary-limits.txt"

# 2. 사용량: docker stats (MemUsage = cgroup usage - inactive file)
docker stats --no-stream --format '{{.Name}}	{{.MemUsage}}	{{.MemPerc}}	{{.CPUPerc}}' $ids | sort > "$OUT/docker-stats.tsv"

# 3. cAdvisor working set (Prometheus 즉시 조회)
curl -s -G http://127.0.0.1:19090/api/v1/query --data-urlencode 'query=container_memory_working_set_bytes{name=~"aiops-.+"}' > "$OUT/cadvisor-working-set.json"
python3 - "$OUT" <<'PY'
import json, sys
out = sys.argv[1]
data = json.load(open(f"{out}/cadvisor-working-set.json"))["data"]["result"]
rows = sorted((r["metric"]["name"], float(r["value"][1])) for r in data)
total = sum(v for _, v in rows)
with open(f"{out}/summary-working-set.txt", "w") as f:
    f.write(f"cadvisor_series={len(rows)}\ncadvisor_working_set_sum_mib={total/1048576:.1f}\n")
    for n, v in rows:
        f.write(f"{n}\t{v/1048576:.1f}\n")
PY

# 4. Colima VM 메모리
{ colima list; colima ssh -- free -m; colima ssh -- sh -c 'grep -E "MemTotal|MemAvailable|MemFree" /proc/meminfo'; } > "$OUT/colima-vm.txt" 2>&1

# 5. 스모크
{
  echo "## chat-api 메시지 1건 (대화 생성 -> 메시지)"
  conv=$(curl -s -m 10 -X POST http://127.0.0.1:8080/v1/conversations -H 'Content-Type: application/json' -H "Idempotency-Key: $(uuidgen)" \
    -d '{"workspace_id":"00000000-0000-4000-8000-000000000001","agent_id":"00000000-0000-4000-8000-000000000102"}')
  echo "conversation: $conv" | cut -c1-300
  cid=$(echo "$conv" | python3 -c 'import sys,json; print(json.load(sys.stdin)["conversation_id"])')
  curl -s -m 40 -o "$OUT/chat-response.json" -w 'http_status=%{http_code} time_total=%{time_total}\n' -X POST "http://127.0.0.1:8080/v1/conversations/$cid/messages" \
    -H 'Content-Type: application/json' -H "Idempotency-Key: $(uuidgen)" -d '{"content":"ping"}'
  echo "## redis 멱등 스모크"
  make -s redis-smoke 2>&1 | tail -3
  echo "## alert-smoke (Alertmanager -> sink)"
  make -s alert-smoke 2>&1 | tail -3
} > "$OUT/smoke.txt" 2>&1
cat "$OUT/smoke.txt"
head -4 "$OUT/summary-limits.txt" "$OUT/summary-working-set.txt"
