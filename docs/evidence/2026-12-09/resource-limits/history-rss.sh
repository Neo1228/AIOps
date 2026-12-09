#!/usr/bin/env bash
# EXP-0096: Prometheus 이력 전체(retention 7d 중 존재하는 구간)의 프로세스 RSS·JVM 메모리 분포. cAdvisor 이력(약 1시간)을 보완한다.
# 사용: bash docs/evidence/2026-12-09/resource-limits/history-rss.sh > history-rss-<태그>.txt
set -euo pipefail
P=http://127.0.0.1:19090
q() {
  echo "### $1"
  curl -sG "$P/api/v1/query" --data-urlencode "query=$1" | python3 -c '
import json, sys
for r in sorted(json.load(sys.stdin)["data"]["result"], key=lambda r: tuple(sorted(r["metric"].items()))):
    labels = {k: v for k, v in r["metric"].items() if k in ("job", "area", "id")}
    value = float(r["value"][1])
    print(labels, int(value) if "count_over_time" in sys.argv[1] else f"{value / 1048576:.1f} MiB")
' "$1"
}
echo "# date: $(date -u +%FT%TZ)"
q 'count_over_time(jvm_memory_used_bytes{job="chat-api",area="heap",id="Eden Space"}[7d])'  # 표본 수 x 15 s = 이력 길이 (결측 없다고 가정)
q 'max by (job) (max_over_time(process_resident_memory_bytes[7d]))'
q 'max by (job) (quantile_over_time(0.95, process_resident_memory_bytes[7d]))'
q 'max by (job) (quantile_over_time(0.5, process_resident_memory_bytes[7d]))'
q 'max by (job) (max_over_time(sum by (job, instance) (jvm_memory_used_bytes{area="heap"})[7d:15s]))'
q 'max by (job) (max_over_time(sum by (job, instance) (jvm_memory_used_bytes{area="nonheap"})[7d:15s]))'
q 'max by (job) (max_over_time(jvm_gc_live_data_size_bytes[7d]))'
q 'max by (job) (max_over_time(jvm_buffer_memory_used_bytes[7d]))'
q 'max by (job) (jvm_memory_max_bytes{area="heap"})'
q 'sum by (job) (jvm_memory_max_bytes{area="heap"})'
