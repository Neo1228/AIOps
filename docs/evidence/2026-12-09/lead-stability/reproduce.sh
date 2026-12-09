#!/usr/bin/env bash
# 대표 원인 선정 재생 전후 비교 재현 (EXP-0095). 저장소 루트에서 실행. DB·Docker·Ollama 불필요.
# 선행: experiments/runs/p*/ (git 제외 원시 데이터), uv. 기준선 = before-source-commit.txt의 커밋 소스.
set -euo pipefail
OUT=docs/evidence/2026-12-09/lead-stability
BEFORE_SHA=$(cat "$OUT/before-source-commit.txt")
TREE=$(mktemp -d)
git archive "$BEFORE_SHA" intelligence/src | tar -x -C "$TREE"
PYTHONPATH="$TREE/intelligence/src" uv run --project intelligence python experiments/tools/lead_replay.py \
  --label before --out "$OUT/replay-before.json" > "$OUT/replay-before.stdout.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --label after --out "$OUT/replay-after.json" > "$OUT/replay-after.stdout.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --compare "$OUT/replay-before.json" "$OUT/replay-after.json" --out "$OUT/compare.txt"
