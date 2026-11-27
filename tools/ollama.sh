#!/usr/bin/env bash
# 호스트 Ollama 수동 기동·종료 (ADR-0003). 상주 서비스(brew services) 미사용: 실험 시에만 기동
#   tools/ollama.sh start | stop | status
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.run"
PID_FILE="$RUN_DIR/ollama.pid"
LOG_FILE="$RUN_DIR/ollama.log"
ENDPOINT="${OLLAMA_ENDPOINT:-http://127.0.0.1:11434}"
REQUIRED_MODELS=("qwen2.5:1.5b" "qwen2.5:3b")

responding() {
  curl -fsS -m 2 "$ENDPOINT/api/version" >/dev/null 2>&1
}

owned_pid() {
  [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null && cat "$PID_FILE"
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
    mkdir -p "$RUN_DIR"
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
  if pid="$(owned_pid)"; then
    kill "$pid"
    rm -f "$PID_FILE"
    echo "ollama: 종료 (pid $pid)"
  elif responding; then
    echo "ollama: 이 스크립트 밖에서 실행된 프로세스. 수동 종료 필요" >&2
    exit 1
  else
    rm -f "$PID_FILE"
    echo "ollama: 미실행"
  fi
}

status() {
  if responding; then
    echo "ollama: 실행 중 ($ENDPOINT)"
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
