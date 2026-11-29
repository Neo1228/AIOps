#!/usr/bin/env bash
# 시나리오 파일 목록의 반복 실행(평가 데이터 확대, ROADMAP P1-07). 실행 순서: 반복 회차 바깥, 파일 목록 안쪽
#
# 사용: experiments/tools/run_batch.sh [-n 반복] [-l 기록 파일] <시나리오.toml>...
# 선행: make up, LLM 응답 필요 시 make llm-up (종료 후 make llm-down)
#
# 환경 변수(기본값):
#   PHASE_SECONDS=20 RPS=1          모든 단계 길이·RPS 일괄 변경 (runner --phase-seconds --rps)
#   SEED_BASE=(미지정)               지정 시 반복 회차별 시드 = SEED_BASE + 회차 − 1 (runner --seed: 메시지 선택·무관 변경 시각). 미지정 = 시나리오 시드
#   RUNS_DIR=experiments/runs       관측 데이터 위치 (runner --runs-dir)
#   GROUND_TRUTH_DIR=evaluation/ground-truth  정답 위치 (runner --ground-truth-dir)
#   COOLDOWN_SECONDS=10             실행 간 최소 대기
#   COOLDOWN_MAX_SECONDS=300        최소 대기 후 agent-orchestrator 게이지 aiops_agent_runs_outcome_unknown = 0까지 조회하는 상한.
#                                   결과 미확인 Run 정리(reconcile after 2m + interval 30s)의 다음 실행 구간 잔류 방지 (#93)
#   COOLDOWN_POLL_SECONDS=5         게이지 조회 간격 (게이지 캐시 최대 5 s)
#   COOLDOWN_FALLBACK_SECONDS=160   게이지 조회 불가(지표 부재·응답 실패) 시 고정 대기(실행 종료부터). 정리 주기 2m + 30s 이상
#   ORCHESTRATOR_METRICS_URL=http://127.0.0.1:8081/actuator/prometheus  게이지 조회 대상
#   LLM_PROVIDER_URL=http://127.0.0.1:8090 USAGE_SERVICE_URL=http://127.0.0.1:8083  주입 해제 독립 확인 대상
#   SSM_ENDPOINT_URL=http://127.0.0.1:4566  SSM 복원 독립 확인 대상 (실행별 changes.jsonl의 실행 전 값, tools/ssm_restore_check.py)
#
# 기록 파일(TSV): 첫 줄 시작 시각(UTC), 실행마다 1줄(시각, 회차, 시나리오 파일, run_id, 종료 코드, 해제 확인,
#   실제 대기 초, 대기 결과), 끝 줄 종료 시각
#   대기 결과: drained(게이지 0), timeout(상한 도달, 게이지 값 병기), fallback(게이지 조회 불가 → 고정 대기),
#              last(마지막 실행, 대기 없음), stopped(중단 조건), interrupted(대기 중 신호)
#   run_id "-": 실행 디렉터리 할당 전 실패(runs_before·runs_after 차이로 확인)
# 자원 표본(ROADMAP P3-00): 실행마다 시작 직전·종료 직후 aiops-* 컨테이너 `docker stats --no-stream` + 호스트 load average를
#   실행 디렉터리 resources.jsonl에 2줄 기록. 관측 데이터: 시각·지점(start|end)·수치만, 시나리오 정보 미기록 (AGENTS.md R4).
#   docker 조회 실패 시 error 필드 기록 후 계속. run_id 미할당 실행은 미기록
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
seed_base="${SEED_BASE:-}"
runs_dir="${RUNS_DIR:-experiments/runs}"
ground_truth_dir="${GROUND_TRUTH_DIR:-evaluation/ground-truth}"
cooldown_min="${COOLDOWN_SECONDS:-10}"
cooldown_max="${COOLDOWN_MAX_SECONDS:-300}"
cooldown_poll="${COOLDOWN_POLL_SECONDS:-5}"
cooldown_fallback="${COOLDOWN_FALLBACK_SECONDS:-160}"
orchestrator_metrics_url="${ORCHESTRATOR_METRICS_URL:-http://127.0.0.1:8081/actuator/prometheus}"
provider_url="${LLM_PROVIDER_URL:-http://127.0.0.1:8090}"
usage_url="${USAGE_SERVICE_URL:-http://127.0.0.1:8083}"
ssm_url="${SSM_ENDPOINT_URL:-http://127.0.0.1:4566}"
log_file="${log_file:-$runs_dir/batch-$(date -u +%Y%m%dT%H%M%SZ).tsv}"

case "$seed_base" in *[!0-9]*) echo "SEED_BASE must be a non-negative integer: $seed_base" >&2 && exit 2 ;; esac

for value in "$cooldown_min" "$cooldown_max" "$cooldown_poll" "$cooldown_fallback"; do
  case "$value" in '' | *[!0-9]*) echo "cooldown settings must be non-negative integers: $value" >&2 && exit 2 ;; esac
done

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

# 실행기가 바꾼 SSM 파라미터의 실행 전 값 복원 확인(changes.jsonl 기준, 변경 0건이면 통과). 실행기 자체 확인과 별개
ssm_restored() {
  [ -n "$1" ] || return 0
  uv run --project experiments --locked python experiments/tools/ssm_restore_check.py \
    --runs-dir "$runs_dir" --ssm-endpoint-url "$ssm_url" "$1" >&2
}

# 결과 미확인 Run 수(게이지 표본 합). 응답 실패·게이지 부재 시 실패 반환
outcome_unknown_runs() {
  local body
  body="$(curl -sf --max-time 5 "$orchestrator_metrics_url")" || return 1
  awk '/^aiops_agent_runs_outcome_unknown[{ ]/ { total += $NF; found = 1 }
    END { if (!found) exit 1; printf "%d\n", total }' <<<"$body"
}

# 호스트 load average [1m, 5m, 15m] JSON 배열. Linux /proc/loadavg, macOS sysctl vm.loadavg("{ 1.23 1.45 1.67 }"). 조회 불가 시 null
host_load_avg() {
  local values=""
  if [ -r /proc/loadavg ]; then
    values="$(awk '{ printf "%s,%s,%s", $1, $2, $3 }' /proc/loadavg)"
  elif values="$(sysctl -n vm.loadavg 2>/dev/null)"; then
    values="$(awk '{ printf "%s,%s,%s", $2, $3, $4 }' <<<"$values")"
  fi
  case "$values" in
    *[!0-9.,]* | '' | *,,* | ,* | *,) echo null ;;
    *) printf '[%s]\n' "$values" ;;
  esac
}

# 자원 표본 JSON 1줄: point(start|end), at(조회 시작 UTC), host_load_avg, host_cpus, containers(docker stats `{{json .}}` 원문 배열)
# 대상: Compose 프로젝트 aiops 실행 중 컨테이너(이름 aiops-<서비스>-<n>). docker stats --no-stream 1회 약 2초
# Docker VM 가용 메모리(MiB): 컨테이너 안 /proc/meminfo MemAvailable. 조회 실패 시 null
vm_free_mib() {
  local kb
  kb="$(docker run --rm alpine:3 awk '/MemAvailable/ {print $2}' /proc/meminfo 2>/dev/null)" || kb=""
  case "$kb" in '' | *[!0-9]*) echo null ;; *) echo $((kb / 1024)) ;; esac
}

resource_sample() {
  local at names containers="" error="" cpus
  at="$(utc_now)"
  cpus="$(getconf _NPROCESSORS_ONLN 2>/dev/null)" || cpus=""
  case "$cpus" in '' | *[!0-9]*) cpus=null ;; esac
  if ! names="$(docker ps --filter label=com.docker.compose.project=aiops --format '{{.Names}}' 2>/dev/null)"; then
    error="docker ps failed"
  elif [ -z "$names" ]; then
    error="no running aiops containers"
  else
    # 컨테이너 이름: 공백·glob 문자 없음(Compose 규칙) → 단어 분리 의도
    # shellcheck disable=SC2086
    if ! containers="$(docker stats --no-stream --format '{{json .}}' $names 2>/dev/null | paste -s -d, -)"; then
      containers=""
      error="docker stats failed"
    fi
  fi
  local owner states=""
  owner="$(tools/ollama.sh owner 2>/dev/null || true)"
  # 컨테이너 재시작·OOM 종료 여부: 실행 도중 소멸을 실행 직후 판별 (실측: usage-service OOMKilled)
  if [ -n "$names" ]; then
    # shellcheck disable=SC2086
    states="$(docker inspect --format '{"name":"{{.Name}}","restart_count":{{.RestartCount}},"oom_killed":{{.State.OOMKilled}},"started_at":"{{.State.StartedAt}}"}' $names 2>/dev/null | paste -s -d, -)" || states=""
  fi
  printf '{"point":"%s","at":"%s","host_load_avg":%s,"host_cpus":%s,"ollama_pid":%s,"vm_free_mib":%s,"container_states":[%s],"containers":[%s]%s}\n' \
    "$1" "$at" "$(host_load_avg)" "$cpus" "${owner:-null}" "$(vm_free_mib)" "$states" "$containers" "${error:+,\"error\":\"$error\"}"
}

# LLM 상류 가용성: llm-provider /health/upstream 200 + 공용 pidfile 소유 Ollama pid 기록(ollama_owner)
llm_available() {
  ollama_owner="$(tools/ollama.sh owner 2>/dev/null || true)"
  curl -fsS -m 5 "$provider_url/health/upstream" >/dev/null 2>&1
}

# 실행 간 대기: 최소 대기 → 게이지 0까지 조회(상한) / 게이지 조회 불가 시 고정 대기. 결과: cooldown_waited, cooldown_result
cooldown_started=0
cooldown() {
  local elapsed value
  cooldown_started="$(date +%s)"
  sleep "$cooldown_min"
  while :; do
    elapsed=$(($(date +%s) - cooldown_started))
    if ! value="$(outcome_unknown_runs)"; then
      if [ "$elapsed" -lt "$cooldown_fallback" ]; then sleep $((cooldown_fallback - elapsed)); fi
      cooldown_result=fallback
      break
    fi
    if [ "$value" -eq 0 ]; then
      cooldown_result=drained
      break
    fi
    if [ "$elapsed" -ge "$cooldown_max" ]; then
      cooldown_result="timeout(outcome_unknown=$value)"
      break
    fi
    sleep "$cooldown_poll"
  done
  cooldown_waited=$(($(date +%s) - cooldown_started))
}

mkdir -p "$(dirname "$log_file")" "$runs_dir"
before="$(list_runs | tr '\n' ' ')"
{
  printf '# batch_started_at=%s phase_seconds=%s rps=%s repeats=%s runs_dir=%s ground_truth_dir=%s\n' \
    "$(utc_now)" "$phase_seconds" "$rps" "$repeats" "$runs_dir" "$ground_truth_dir"
  printf '# cooldown_min=%s cooldown_max=%s cooldown_poll=%s cooldown_fallback=%s orchestrator_metrics_url=%s\n' \
    "$cooldown_min" "$cooldown_max" "$cooldown_poll" "$cooldown_fallback" "$orchestrator_metrics_url"
  printf '# runs_before=%s\n' "$before"
  printf 'started_at\trepeat\tscenario_file\trun_id\texit_code\tfaults_cleared\tcooldown_seconds\tcooldown_result\n'
} >>"$log_file"

finish() {
  tools/ollama.sh release $$ || true
  local after
  after="$(list_runs | tr '\n' ' ')"
  {
    printf '# runs_after=%s\n' "$after"
    printf '# batch_ended_at=%s\n' "$(utc_now)"
  } >>"$log_file"
}
trap finish EXIT

# 실행 중 신호: 진행 중 실행의 기록 1줄(종료 코드 130) 후 종료. 실행기는 같은 신호로 정리 경로 수행
# 대기 중 신호: 대기 직전 실행의 기록 1줄(대기 결과 interrupted) 후 종료
output_file=""
resource_file=""
current=""
pending=""
interrupted() {
  if [ -n "$current" ]; then
    local run_id=""
    [ -n "$output_file" ] && run_id="$(sed -n 's/^run_id=\([^ ]*\).*/\1/p' "$output_file" | head -n 1)"
    printf '%s\t%s\t130\t-\t-\t-\n' "$current" "${run_id:--}" >>"$log_file"
  elif [ -n "$pending" ]; then
    printf '%s\t%s\tinterrupted\n' "$pending" "$(($(date +%s) - cooldown_started))" >>"$log_file"
  fi
  [ -z "$output_file" ] || rm -f "$output_file"
  [ -z "$resource_file" ] || rm -f "$resource_file"
  exit 130
}
trap interrupted INT TERM

tools/ollama.sh acquire $$
faults_cleared || {
  echo "fault injection active before batch; refusing to start" >&2
  exit 3
}

total=$(($# * repeats))
count=0
for ((rep = 1; rep <= repeats; rep++)); do
  for scenario in "$@"; do
    count=$((count + 1))
    echo "[$count/$total] repeat=$rep scenario=$scenario" >&2
    free_mib="$(vm_free_mib)"
    if [ "$free_mib" != null ] && [ "$free_mib" -lt "${MIN_VM_FREE_MIB:-1024}" ]; then
      echo "stopping batch: Docker VM available memory ${free_mib} MiB < ${MIN_VM_FREE_MIB:-1024} MiB (OOM risk)" >&2
      exit 4
    fi
    llm_available || {
      echo "stopping batch: LLM upstream unavailable before run (llm-provider /health/upstream, ollama owner ${ollama_owner:-none})" >&2
      exit 4
    }
    resource_file="$(mktemp)"
    resource_sample start >"$resource_file"
    started="$(utc_now)"
    output_file="$(mktemp)"
    current="$(printf '%s\t%s\t%s' "$started" "$rep" "$scenario")"
    set +e
    seed_args=()
    if [ -n "$seed_base" ]; then seed_args=(--seed "$((seed_base + rep - 1))"); fi
    uv run --project experiments --locked python -m aiops_experiments.runner \
      --scenario "$scenario" --phase-seconds "$phase_seconds" --rps "$rps" "${seed_args[@]}" \
      --runs-dir "$runs_dir" --ground-truth-dir "$ground_truth_dir" 2>&1 | tee "$output_file" >&2
    code="${PIPESTATUS[0]}"
    set -e
    resource_sample end >>"$resource_file"
    llm_after=yes
    llm_available || llm_after=no
    run_id="$(sed -n 's/^run_id=\([^ ]*\).*/\1/p' "$output_file" | head -n 1)"
    if [ -n "$run_id" ] && [ -d "$runs_dir/$run_id" ]; then
      cat "$resource_file" >"$runs_dir/$run_id/resources.jsonl"
    fi
    rm -f "$output_file" "$resource_file"
    resource_file=""
    output_file=""
    current=""
    cleared=no
    if faults_cleared && ssm_restored "$run_id"; then cleared=yes; fi
    if [ "$llm_after" != yes ]; then
      echo "stopping batch: LLM upstream became unavailable during run ${run_id:--} (mark run invalid)" >&2
      printf '%s\t%s\t%s\t%s\t%s\t%s\t0\tllm_unavailable\n' "$started" "$rep" "$scenario" "${run_id:--}" "$code" "$cleared" >>"$log_file"
      exit 4
    fi
    row="$(printf '%s\t%s\t%s\t%s\t%s\t%s' "$started" "$rep" "$scenario" "${run_id:--}" "$code" "$cleared")"
    case "$code" in
      2 | 3 | 130)
        printf '%s\t0\tstopped\n' "$row" >>"$log_file"
        echo "stopping batch: runner exit code $code" >&2
        exit "$code"
        ;;
    esac
    if [ "$cleared" != yes ]; then
      printf '%s\t0\tstopped\n' "$row" >>"$log_file"
      echo "stopping batch: fault injection or SSM change still active after run ${run_id:--}" >&2
      exit 3
    fi
    if [ "$count" -lt "$total" ]; then
      pending="$row"
      cooldown
      pending=""
      printf '%s\t%s\t%s\n' "$row" "$cooldown_waited" "$cooldown_result" >>"$log_file"
      echo "cooldown: ${cooldown_waited}s ($cooldown_result)" >&2
    else
      printf '%s\t0\tlast\n' "$row" >>"$log_file"
    fi
  done
done
echo "batch log: $log_file" >&2
