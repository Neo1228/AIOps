#!/usr/bin/env bash
# EXP-0096: Docker 로그 파일·볼륨(du)·Prometheus·Loki·Tempo·OTel 출력 디스크 사용량을 읽기 전용으로 측정한다.
# 사용: bash docs/evidence/2026-12-09/resource-limits/measure-disk.sh <태그> (산출: disk-<태그>.txt)
set -euo pipefail
cd "$(dirname "$0")"
tag="${1:?tag}"
out="disk-${tag}.txt"
{
  echo "# date: $(date -u +%FT%TZ)"
  echo "## docker log files (KiB, json-file, name = container)"
  names=$(docker ps -a --format '{{.ID}} {{.Names}}' --no-trunc)
  docker run --rm -v /var/lib/docker/containers:/c:ro --entrypoint sh alpine:3.20 -c \
    'for f in /c/*/*-json.log*; do [ -f "$f" ] && printf "%s\t%s\n" "$(du -k "$f" | cut -f1)" "$(basename "$f")"; done' |
    while IFS=$'\t' read -r kib file; do
      id="${file%%-json.log*}"
      name=$(printf '%s\n' "$names" | awk -v id="$id" '$1 == id {print $2}')
      printf '%s\t%s\t%s\n' "$kib" "${name:-unknown}" "$file"
    done | sort -rn | awk -F'\t' '$2 ~ /^aiops-/ {print}'
  echo "## du of volume roots (KiB)"
  for v in $(docker volume ls -q | grep '^aiops_'); do
    printf '%s\t%s\n' "$(docker run --rm -v "$v":/v:ro --entrypoint sh alpine:3.20 -c 'du -sk /v | cut -f1')" "$v"
  done | sort -rn
  echo "## otel output (host path infra/otel/output, KiB)"
  du -sk ../../../../infra/otel/output/* 2>/dev/null || true
} >"$out"
echo "$out"
