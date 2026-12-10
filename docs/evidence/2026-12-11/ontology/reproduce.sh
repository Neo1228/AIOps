#!/usr/bin/env bash
# 온톨로지 도입 전후 재생 비교 재현 (EXP-0104). 저장소 루트에서 실행. DB·Docker·Ollama 불필요.
# 선행: experiments/runs/p*/ (git 제외 원시 데이터), uv. 기준선 = before-source-commit.txt 커밋의 intelligence/src (온톨로지 도입 전 소스).
set -euo pipefail
OUT=docs/evidence/2026-12-11/ontology
BEFORE_SHA=$(cat "$OUT/before-source-commit.txt")
TREE=$(mktemp -d)
git archive "$BEFORE_SHA" intelligence/src | tar -x -C "$TREE"
PYTHONPATH="$TREE/intelligence/src" uv run --project intelligence python experiments/tools/lead_replay.py \
  --label before --out "$OUT/replay-before.json" > "$OUT/replay-before.stdout.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --label after --out "$OUT/replay-after.json" > "$OUT/replay-after.stdout.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --compare "$OUT/replay-before.json" "$OUT/replay-after.json" --out "$OUT/compare.txt"
# 탐색 절제 (통합하지 않음): 경로 가정을 온톨로지 호출 경로로 교체
uv run --project intelligence python "$OUT/path_replay.py" --out "$OUT/replay-path.json" > "$OUT/replay-path.stdout.txt"
uv run --project intelligence python "$OUT/path_replay.py" --exclude-entry --out "$OUT/replay-path-exclude-entry.json" \
  > "$OUT/replay-path-exclude-entry.stdout.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --compare "$OUT/replay-before.json" "$OUT/replay-path.json" --out "$OUT/compare-path.txt"
uv run --project intelligence python experiments/tools/lead_replay.py \
  --compare "$OUT/replay-before.json" "$OUT/replay-path-exclude-entry.json" --out "$OUT/compare-path-exclude-entry.txt"
# 온톨로지 ↔ 저장소 정합 검사
(cd intelligence && uv run --locked python -m incident_intelligence.ontology) | tee "$OUT/consistency.txt"
# 호출 비용, runbook 변이 시험
for _ in 1 2 3; do uv run --project intelligence python "$OUT/microbench.py"; done > "$OUT/microbench.txt"
uv run --project intelligence python "$OUT/runbook_mutations.py" > "$OUT/runbook-mutations.txt"
