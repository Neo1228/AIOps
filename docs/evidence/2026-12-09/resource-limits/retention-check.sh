#!/usr/bin/env bash
# EXP-0096: Loki 청크·Tempo 블록의 가장 오래된 파일 나이로 보존 기간 동작을 확인한다 (읽기 전용 마운트).
# 사용: bash docs/evidence/2026-12-09/resource-limits/retention-check.sh >> disk-details-<태그>.txt
set -euo pipefail
# shellcheck disable=SC2016
age='now=$(date +%s); oldest=$(find "$1" -type f -exec stat -c %Y {} + | sort -n | head -1); echo oldest_age_hours=$(( (now - oldest) / 3600 )) files=$(find "$1" -type f | wc -l) kib=$(du -sk "$1" | cut -f1)'
echo "## loki chunks (/loki/chunks, retention_period 24h)"
docker run --rm -v aiops_loki-data:/v:ro --entrypoint sh alpine:3.20 -c "$age" _ /v/chunks
echo "## tempo blocks (/var/tempo/blocks, block_retention 24h)"
docker run --rm -v aiops_tempo-data:/v:ro --entrypoint sh alpine:3.20 -c "$age" _ /v/blocks
