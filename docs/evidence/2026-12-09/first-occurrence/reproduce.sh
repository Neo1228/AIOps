#!/usr/bin/env bash
# 첫 발생 자율도 재생 전후 비교 재현 (EXP-0097). 저장소 루트에서 실행. DB·Docker·Ollama 불필요.
# 선행: experiments/runs/p*/ (git 제외 원시 데이터), uv. 기준선 = before-source-commit.txt 커밋의 소스(작업 트리 변경 전 HEAD).
set -euo pipefail
OUT=docs/evidence/2026-12-09/first-occurrence
BEFORE_SHA=$(cat "$OUT/before-source-commit.txt")
TREE=$(mktemp -d)
git archive "$BEFORE_SHA" intelligence/src | tar -x -C "$TREE"
replay() { # <before|after> <arm> [replay.py 인자...]
  local side=$1 arm=$2; shift 2
  local path=""
  [ "$side" = before ] && path="$TREE/intelligence/src"
  PYTHONPATH="$path" uv run --project intelligence python experiments/tools/lead_replay.py \
    --label "$arm-$side" --out "$OUT/replay-$arm-$side.json" "$@" > "$OUT/replay-$arm-$side.stdout.txt"
}
# A1: 배포 목록(testbed.toml, 운영자 선언 그대로)
# A2: 승인 요구 변형(testbed-approval.toml, requires_approval = true 명시): 명시 요구는 유지되어야 함
# A3: 운영자 선언 없음 가정(testbed.toml에서 requires_approval 전부 미선언)
# 무효 시험 p19·p19b(EXP-0032: 두 프로세스 동시 실행, 결과 사용 금지)는 기본 제외
INVALID=(--exclude-trial p19 p19b)
for side in before after; do
  replay $side A1-declared "${INVALID[@]}"
  replay $side A2-approval-required --runbooks intelligence/runbooks/testbed-approval.toml "${INVALID[@]}"
  replay $side A3-undeclared --approval-flag unset "${INVALID[@]}"
done
# 절제: 근거 보강 없음(구조 조건만) vs 포화 근거(기본)
replay after A3-structure-only --approval-flag unset --saturation-evidence -1 "${INVALID[@]}"
# 민감도: 무효 시험 포함 (EXP-0095와 같은 57건 입력)
for side in before after; do
  replay $side S1-undeclared-incl-invalid --approval-flag unset
done
for arm in A1-declared A2-approval-required A3-undeclared S1-undeclared-incl-invalid; do
  uv run --project intelligence python experiments/tools/lead_replay.py \
    --compare "$OUT/replay-$arm-before.json" "$OUT/replay-$arm-after.json" --out "$OUT/compare-$arm.txt" > /dev/null
done
uv run --project intelligence python experiments/tools/lead_replay.py --out "$OUT/breakdown.txt" --breakdown \
  "$OUT"/replay-A1-declared-before.json "$OUT"/replay-A1-declared-after.json \
  "$OUT"/replay-A2-approval-required-before.json "$OUT"/replay-A2-approval-required-after.json \
  "$OUT"/replay-A3-undeclared-before.json "$OUT"/replay-A3-undeclared-after.json \
  "$OUT"/replay-A3-structure-only-after.json \
  "$OUT"/replay-S1-undeclared-incl-invalid-before.json "$OUT"/replay-S1-undeclared-incl-invalid-after.json > /dev/null
uv run --project intelligence python experiments/tools/lead_replay.py --recorded-outcomes "${INVALID[@]}" \
  --out "$OUT/recorded-outcomes.txt" > /dev/null
