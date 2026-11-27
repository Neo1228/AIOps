#!/usr/bin/env bash
# 시나리오 파일 목록의 반복 실행(평가 데이터 확대, ROADMAP P1-07). 실행 순서: 반복 회차 바깥, 파일 목록 안쪽
#
# 사용: experiments/tools/run_batch.sh [-n 반복] [-l 기록 파일] <시나리오.toml>...
# 선행: make up, LLM 응답 필요 시 make llm-up (종료 후 make llm-down)
#
# 환경 변수(기본값):
#   PHASE_SECONDS=20 RPS=1          모든 단계 길이·RPS 일괄 변경 (runner --phase-seconds --rps)
#   RUNS_DIR=experiments/runs       관측 데이터 위치 (runner --runs-dir)
#   GROUND_TRUTH_DIR=evaluation/ground-truth  정답 위치 (runner --ground-truth-dir)
#   COOLDOWN_SECONDS=160            실행 간 대기. agent-orchestrator 결과 미확인 Run 정리(reconcile after 2m + interval 30s)가
#                                   다음 실행 구간으로 넘어가지 않는 최소값 (EXP-0007 실행 간 잔류 영향)
#   LLM_PROVIDER_URL=http://127.0.0.1:8090 USAGE_SERVICE_URL=http://127.0.0.1:8083  주입 해제 독립 확인 대상
#
# 기록 파일(TSV): 첫 줄 시작 시각(UTC), 실행마다 1줄(시각, 회차, 시나리오 파일, run_id, 종료 코드, 해제 확인), 끝 줄 종료 시각
#   run_id "-": 실행 디렉터리 할당 전 실패(runs_before·runs_after 차이로 확인)
# 중단 조건: 종료 코드 2(시나리오 거부), 3(주입 해제 미확인), 130(신호), 실행 후 주입 잔존. 종료 코드 1은 기록 후 계속
set -euo pipefail

usage() {
  echo "usage: $0 [-n repeats] [-l log_file] <scenario.toml>..." >&2
  exit 2
}

repeats=1
log_file=""
while getopts "n:l:h" opt; do
  case "$opt" in
    n) repeats="$OPTARG" ;;
    l) log_file="$OPTARG" ;;
    *) usage ;;
  esac
done
shift $((OPTIND - 1))
[ "$#" -ge 1 ] || usage
case "$repeats" in '' | *[!0-9]* | 0) echo "repeats must be a positive integer: $repeats" >&2 && exit 2 ;; esac

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

phase_seconds="${PHASE_SECONDS:-20}"
rps="${RPS:-1}"
runs_dir="${RUNS_DIR:-experiments/runs}"
ground_truth_dir="${GROUND_TRUTH_DIR:-evaluation/ground-truth}"
cooldown="${COOLDOWN_SECONDS:-160}"
provider_url="${LLM_PROVIDER_URL:-http://127.0.0.1:8090}"
usage_url="${USAGE_SERVICE_URL:-http://127.0.0.1:8083}"
log_file="${log_file:-$runs_dir/batch-$(date -u +%Y%m%dT%H%M%SZ).tsv}"

for scenario in "$@"; do
  [ -f "$scenario" ] || {
    echo "scenario file not found: $scenario" >&2
    exit 2
  }
done

utc_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

list_runs() { find "$runs_dir" -mindepth 1 -maxdepth 1 -type d -name 'r-*' -exec basename {} \; | sort; }

# 관리 API 상태의 active=false 확인(active=true 0건 + active=false 존재). 실행기 자체 확인과 별개의 독립 확인 (AGENTS.md R6)
fault_inactive() {
  local body
  body="$(curl -sf --max-time 5 "$1")" || return 1
  ! grep -Eq '"active"[[:space:]]*:[[:space:]]*true' <<<"$body" &&
    grep -Eq '"active"[[:space:]]*:[[:space:]]*false' <<<"$body"
}

faults_cleared() {
  fault_inactive "$provider_url/admin/faults" && fault_inactive "$usage_url/admin/faults/db-connection-hold"
}

mkdir -p "$(dirname "$log_file")" "$runs_dir"
before="$(list_runs | tr '\n' ' ')"
{
  printf '# batch_started_at=%s phase_seconds=%s rps=%s repeats=%s runs_dir=%s ground_truth_dir=%s\n' \
    "$(utc_now)" "$phase_seconds" "$rps" "$repeats" "$runs_dir" "$ground_truth_dir"
  printf '# runs_before=%s\n' "$before"
  printf 'started_at\trepeat\tscenario_file\trun_id\texit_code\tfaults_cleared\n'
} >>"$log_file"

finish() {
  local after
  after="$(list_runs | tr '\n' ' ')"
  {
    printf '# runs_after=%s\n' "$after"
    printf '# batch_ended_at=%s\n' "$(utc_now)"
  } >>"$log_file"
}
trap finish EXIT

# 실행 중 신호: 진행 중 실행의 기록 1줄(종료 코드 130) 후 종료. 실행기는 같은 신호로 정리 경로 수행
output_file=""
current=""
interrupted() {
  if [ -n "$current" ]; then
    local run_id=""
    [ -n "$output_file" ] && run_id="$(sed -n 's/^run_id=\([^ ]*\).*/\1/p' "$output_file" | head -n 1)"
    printf '%s\t%s\t130\t-\n' "$current" "${run_id:--}" >>"$log_file"
  fi
  [ -z "$output_file" ] || rm -f "$output_file"
  exit 130
}
trap interrupted INT TERM

faults_cleared || {
  echo "fault injection active before batch; refusing to start" >&2
  exit 3
}

total=$(($# * repeats))
count=0
for ((rep = 1; rep <= repeats; rep++)); do
  for scenario in "$@"; do
    count=$((count + 1))
    started="$(utc_now)"
    echo "[$count/$total] repeat=$rep scenario=$scenario" >&2
    output_file="$(mktemp)"
    current="$(printf '%s\t%s\t%s' "$started" "$rep" "$scenario")"
    set +e
    uv run --project experiments --locked python -m aiops_experiments.runner \
      --scenario "$scenario" --phase-seconds "$phase_seconds" --rps "$rps" \
      --runs-dir "$runs_dir" --ground-truth-dir "$ground_truth_dir" 2>&1 | tee "$output_file" >&2
    code="${PIPESTATUS[0]}"
    set -e
    run_id="$(sed -n 's/^run_id=\([^ ]*\).*/\1/p' "$output_file" | head -n 1)"
    rm -f "$output_file"
    output_file=""
    current=""
    cleared=no
    if faults_cleared; then cleared=yes; fi
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$started" "$rep" "$scenario" "${run_id:--}" "$code" "$cleared" >>"$log_file"
    case "$code" in
      2 | 3 | 130)
        echo "stopping batch: runner exit code $code" >&2
        exit "$code"
        ;;
    esac
    if [ "$cleared" != yes ]; then
      echo "stopping batch: fault injection still active after run ${run_id:--}" >&2
      exit 3
    fi
    if [ "$count" -lt "$total" ]; then sleep "$cooldown"; fi
  done
done
echo "batch log: $log_file" >&2
