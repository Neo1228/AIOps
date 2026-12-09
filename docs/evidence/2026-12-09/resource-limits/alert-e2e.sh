#!/usr/bin/env bash
# EXP-0096: 실제 컨테이너로 ContainerMemoryNearLimit·ContainerRestarted 알림 firing을 확인한다.
# 임시 컨테이너 2개(aiops-memprobe: 한도 32m에서 tmpfs 29 MB 점유, aiops-oomprobe: 한도 32m 초과 반복 OOM kill)를 띄우고 종료 시 삭제한다.
# 사용: bash docs/evidence/2026-12-09/resource-limits/alert-e2e.sh > alert-e2e.txt
set -uo pipefail
P=http://127.0.0.1:19090
cleanup() { docker rm -f aiops-memprobe aiops-oomprobe >/dev/null 2>&1; }
trap cleanup EXIT
cleanup
echo "# start $(date -u +%FT%TZ)"
docker run -d --name aiops-memprobe --memory 32m --memory-swap 32m --tmpfs /m:size=30m --restart unless-stopped alpine:3.20 \
  sh -c 'dd if=/dev/zero of=/m/f bs=1M count=29 2>/dev/null; sleep 3600' >/dev/null
docker run -d --name aiops-oomprobe --memory 32m --memory-swap 32m --restart unless-stopped alpine:3.20 \
  sh -c 'sleep 40; tail /dev/zero' >/dev/null
for i in $(seq 1 18); do
  sleep 30
  ratio=$(curl -sG $P/api/v1/query --data-urlencode 'query=max(container_memory_working_set_bytes{job="cadvisor",name="aiops-memprobe"})/max(container_spec_memory_limit_bytes{job="cadvisor",name="aiops-memprobe"})' | python3 -c 'import json,sys;r=json.load(sys.stdin)["data"]["result"];print(round(float(r[0]["value"][1]),3) if r else None)')
  alerts=$(curl -sG $P/api/v1/query --data-urlencode 'query=ALERTS{alertname=~"ContainerMemoryNearLimit|ContainerRestarted",name=~"aiops-(mem|oom)probe"}' | python3 -c 'import json,sys;print(sorted((x["metric"]["alertname"],x["metric"]["name"],x["metric"]["alertstate"]) for x in json.load(sys.stdin)["data"]["result"]))')
  echo "t+$((i*30))s memprobe_ratio=$ratio oom_restart_count=$(docker inspect aiops-oomprobe --format '{{.RestartCount}}') alerts=$alerts"
done
echo "# alertmanager active alerts:"
curl -s http://127.0.0.1:19093/api/v2/alerts | python3 -c 'import json,sys;print(sorted((a["labels"]["alertname"],a["labels"].get("name"),a["status"]["state"]) for a in json.load(sys.stdin) if a["labels"]["alertname"] in ("ContainerMemoryNearLimit","ContainerRestarted")))'
echo "# end $(date -u +%FT%TZ)"
