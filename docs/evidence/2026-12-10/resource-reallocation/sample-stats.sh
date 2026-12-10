#!/usr/bin/env bash
# docker stats 표본(5초 간격 목표)을 TSV로 누적. 사용: sample-stats.sh <out.tsv> <seconds>
out=$1; dur=${2:-600}; end=$(( $(date +%s) + dur ))
while [ "$(date +%s)" -lt "$end" ]; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' 2>/dev/null | grep '^aiops-' | sed "s/^/$ts\t/" >> "$out"
  sleep 1
done
