#!/usr/bin/env bash
# infra_metrics preset 1건을 tool-runtime에 실행. 사용: call-preset.sh <preset>
set -eu
curl -s -X POST http://127.0.0.1:8084/v1/tool-executions \
  -H 'Content-Type: application/json' -H "Idempotency-Key: $(uuidgen | tr '[:upper:]' '[:lower:]')" \
  -d "{\"workspace_id\":\"00000000-0000-4000-8000-000000000001\",\"run_id\":\"00000000-0000-4000-8000-000000000217\",\"tool_call_id\":\"call_$1\",\"tool_name\":\"infra_metrics\",\"arguments\":{\"preset\":\"$1\"}}"
