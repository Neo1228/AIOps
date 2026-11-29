#!/usr/bin/env bash
# 호스트 Ollama 수동 기동·종료 (ADR-0003). 상주 서비스(brew services) 미사용: 실험 시에만 기동.
#   tools/ollama.sh start | stop | status | owner | acquire <pid> | release <pid>
#
# 상태 파일은 워크트리와 무관하게 공용 위치(AIOPS_STATE_DIR)에 둔다.
# 워크트리마다 pidfile이 달라 한 곳에서 기동하고 다른 곳에서 종료하지 못하는 문제를 막기 위함.
set -euo pipefail

STATE_DIR="${AIOPS_STATE_DIR:-$HOME/.local/state/aiops}"
PID_FILE="$STATE_DIR/ollama.pid"
LOG_FILE="$STATE_DIR/ollama.log"
LOCK_DIR="$STATE_DIR/llm-users"
ENDPOINT="${OLLAMA_ENDPOINT:-http://127.0.0.1:11435}"
PORT="${ENDPOINT##*:}"
REQUIRED_MODELS=("qwen2.5:1.5b" "qwen2.5:3b")

responding() {
  curl -fsS -m 2 "$ENDPOINT/api/version" >/dev/null 2>&1
}

# 공용 pidfile이 가리키는 살아 있는 프로세스 pid. 없으면 빈 값.
recorded_pid() {
  if [[ -f "$PID_FILE" ]]; then
    local pid
    pid="$(cat "$PID_FILE")"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      echo "$pid"
    fi
  fi
}

# 엔드포인트 포트를 점유한 프로세스 pid. pidfile이 없을 때의 대체 수단.
listener_pid() {
  lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | head -1 || true
}

check_models() {
  local tags missing=()
  tags="$(curl -fsS -m 5 "$ENDPOINT/api/tags")"
  for model in "${REQUIRED_MODELS[@]}"; do
    grep -q "\"name\":\"$model\"" <<<"$tags" || missing+=("$model")
  done
  if ((${#missing[@]})); then
    echo "ollama: 모델 누락 — ${missing[*]} (ollama pull <모델>)" >&2
    return 1
  fi
}

start() {
  command -v ollama >/dev/null || { echo "ollama: 미설치 (brew install ollama)" >&2; exit 1; }
  if responding; then
    local owned listener
    owned="$(recorded_pid)"
    listener="$(listener_pid)"
    if [[ -z "$owned" || "$owned" != "$listener" ]]; then
      # 공용 pidfile 밖 인스턴스(데스크톱 앱·다른 세션의 serve): 설정·수명 미통제 → 실험 중 소멸 위험
      # (실측: S10 배치 중 외부 인스턴스 소멸, llm-provider 502 r-20261128-5115 이후 4회)
      if [[ -n "${AIOPS_ADOPT_OLLAMA:-}" && -n "$listener" ]]; then
        echo "$listener" >"$PID_FILE"
        echo "ollama: 외부 인스턴스 채택 (pid $listener, AIOPS_ADOPT_OLLAMA)"
      else
        echo "ollama: 공용 pidfile 밖 인스턴스가 $PORT 점유 (pid ${listener:-확인 불가}). 종료 후 재기동 또는 AIOPS_ADOPT_OLLAMA=1" >&2
        exit 4
      fi
    else
      echo "ollama: 이미 실행 중 ($ENDPOINT, pid $owned)"
    fi
  else
    mkdir -p "$STATE_DIR"
    # 문맥 창: 기본(약 2,048)은 분석 프롬프트(약 4,800 토큰) 앞부분 절단 → 지시·스키마 소실 (실측 "truncating input prompt" limit=2050 prompt=4812, EXP-0010)
    # 전용 포트 11435: 기본 11434는 다른 프로젝트 세션의 Ollama와 충돌(실측: 다른 작업 디렉터리의 에이전트 세션이 11434에서 기동·종료, EXP-0009·0010 LLM 소멸)
    OLLAMA_HOST="127.0.0.1:$PORT" OLLAMA_CONTEXT_LENGTH="${OLLAMA_CONTEXT_LENGTH:-16384}" nohup ollama serve >"$LOG_FILE" 2>&1 &
    echo $! >"$PID_FILE"
    for _ in $(seq 1 30); do
      responding && break
      sleep 1
    done
    responding || { echo "ollama: 기동 실패, 로그 $LOG_FILE" >&2; exit 1; }
    echo "ollama: 기동 (pid $(cat "$PID_FILE"), 로그 $LOG_FILE)"
  fi
  check_models
}

stop() {
  local pid
  # 사용 중 잠금: 배치(run_batch.sh)가 LLM 사용 중이면 종료 거부
  if [[ -f "$LOCK_DIR/holders" ]]; then
    local holder live=()
    while read -r holder; do
      [[ -n "$holder" ]] && kill -0 "$holder" 2>/dev/null && live+=("$holder")
    done <"$LOCK_DIR/holders"
    if ((${#live[@]})) && [[ -z "${AIOPS_FORCE_LLM_DOWN:-}" ]]; then
      echo "ollama: 사용 중(배치 pid ${live[*]}) — 종료 거부 (강제: AIOPS_FORCE_LLM_DOWN=1)" >&2
      exit 5
    fi
  fi
  pid="$(recorded_pid)"
  if [[ -z "$pid" ]]; then
    # pidfile 밖 인스턴스는 채택 지정 시에만 종료 (start와 대칭, 실측: 미기록 인스턴스 종료 사례)
    local foreign
    foreign="$(listener_pid)"
    if [[ -n "$foreign" ]]; then
      if [[ -n "${AIOPS_ADOPT_OLLAMA:-}" ]]; then
        pid="$foreign"
      else
        echo "ollama: 공용 pidfile 밖 인스턴스(pid $foreign) — 종료하지 않음 (종료: AIOPS_ADOPT_OLLAMA=1)" >&2
        exit 0
      fi
    fi
  fi
  if [[ -n "$pid" ]]; then
    kill "$pid"
    for _ in $(seq 1 10); do
      responding || break
      sleep 1
    done
    rm -f "$PID_FILE"
    if responding; then
      echo "ollama: 종료 실패 (pid $pid 응답 지속)" >&2
      exit 1
    fi
    echo "ollama: 종료 (pid $pid)"
  else
    rm -f "$PID_FILE"
    echo "ollama: 미실행"
  fi
}

status() {
  if responding; then
    local pid
    pid="$(recorded_pid)"
    [[ -n "$pid" ]] || pid="$(listener_pid)"
    echo "ollama: 실행 중 ($ENDPOINT, pid ${pid:-확인 불가})"
    check_models
  else
    echo "ollama: 미실행"
    return 3
  fi
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  owner) recorded_pid ;;
  acquire) mkdir -p "$LOCK_DIR"; echo "${2:?pid}" >>"$LOCK_DIR/holders" ;;
  release) [[ -f "$LOCK_DIR/holders" ]] && { grep -vx "${2:?pid}" "$LOCK_DIR/holders" >"$LOCK_DIR/holders.tmp" || true; mv "$LOCK_DIR/holders.tmp" "$LOCK_DIR/holders"; } ;;
  *) echo "사용법: $0 start|stop|status" >&2; exit 2 ;;
esac
