#!/usr/bin/env bash
# 호스트 Ollama 수동 기동·종료 (ADR-0003). 상주 서비스(brew services) 미사용: 실험 시에만 기동.
#   tools/ollama.sh start | stop | status
#
# 상태 파일은 워크트리와 무관하게 공용 위치(AIOPS_STATE_DIR)에 둔다.
# 워크트리마다 pidfile이 달라 한 곳에서 기동하고 다른 곳에서 종료하지 못하는 문제를 막기 위함.
set -euo pipefail

STATE_DIR="${AIOPS_STATE_DIR:-$HOME/.local/state/aiops}"
PID_FILE="$STATE_DIR/ollama.pid"
LOG_FILE="$STATE_DIR/ollama.log"
ENDPOINT="${OLLAMA_ENDPOINT:-http://127.0.0.1:11434}"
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
    echo "ollama: 이미 실행 중 ($ENDPOINT)"
  else
    mkdir -p "$STATE_DIR"
    nohup ollama serve >"$LOG_FILE" 2>&1 &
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
  pid="$(recorded_pid)"
  if [[ -z "$pid" ]]; then
    pid="$(listener_pid)"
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
  *) echo "사용법: $0 start|stop|status" >&2; exit 2 ;;
esac
