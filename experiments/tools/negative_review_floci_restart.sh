#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2086,SC2164,SC2034,SC2155
# EXP-0109 측정 2: Floci 저장 모드별 재시작·강제 종료 뒤 상태 보존. 일회용 컨테이너만 사용(운영 스택 미접촉).
# 사용: bash experiments/tools/negative_review_floci_restart.sh <출력 디렉터리>
set -euo pipefail

OUT=${1:?출력 디렉터리}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=floci/floci:2.5.0-compat
mkdir -p "$OUT"
LOG="$OUT/floci-restart.tsv"
printf 'mode\tevent\tqueues\tmessages_visible\tssm_pool_size\tssm_history_versions\tsecs_to_healthy\n' >"$LOG"

NAME=nrv-floci

aws_in() { docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 "$NAME" aws "$@"; }

wait_healthy() {
  local start=$SECONDS
  until docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 "$NAME" sh -c \
    'aws sqs get-queue-url --queue-name model-usage-events >/dev/null 2>&1 && aws ssm get-parameter --name /aiops/target/usage-service/db-max-pool-size >/dev/null 2>&1'; do
    sleep 1
    if ((SECONDS - start > 120)); then echo timeout; return 1; fi
  done
  echo $((SECONDS - start))
}

snapshot() {
  local mode=$1 event=$2 secs=${3:-}
  local queues visible pool versions
  queues=$(aws_in sqs list-queues --query 'length(QueueUrls || `[]`)' --output text 2>/dev/null || echo err)
  visible=$(aws_in sqs get-queue-attributes --queue-url http://localhost:4566/000000000000/model-usage-events \
    --attribute-names ApproximateNumberOfMessages --query 'Attributes.ApproximateNumberOfMessages' --output text 2>/dev/null || echo err)
  pool=$(aws_in ssm get-parameter --name /aiops/target/usage-service/db-max-pool-size --query Parameter.Value --output text 2>/dev/null || echo err)
  versions=$(aws_in ssm get-parameter-history --name /aiops/target/usage-service/db-max-pool-size --query 'length(Parameters)' --output text 2>/dev/null || echo err)
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$mode" "$event" "$queues" "$visible" "$pool" "$versions" "$secs" | tee -a "$LOG"
}

run_mode() {
  local mode=$1 volume=$2
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  [[ -n $volume ]] && docker volume rm -f nrv-floci-data >/dev/null 2>&1 || true
  local args=(--name "$NAME" --memory 768m -e FLOCI_INIT_HOOKS_TIMEOUT_SECONDS=180 -e FLOCI_STORAGE_MODE="$mode"
    -e FLOCI_STORAGE_PERSISTENT_PATH=/app/data -e AWS_ACCESS_KEY_ID=test -e AWS_SECRET_ACCESS_KEY=test -e AWS_DEFAULT_REGION=us-east-1
    -v "$ROOT/infra/aws/init/ready.d:/etc/localstack/init/ready.d:ro")
  [[ -n $volume ]] && args+=(-v nrv-floci-data:/app/data)
  docker run -d "${args[@]}" "$IMAGE" >/dev/null
  local secs
  secs=$(wait_healthy)
  snapshot "$mode" after-init "$secs"
  # 운영과 같은 방식의 상태 변경: 파라미터 값 변경(주입 모사) 2회, 큐에 메시지 20건
  aws_in ssm put-parameter --name /aiops/target/usage-service/db-max-pool-size --value 3 --type String --overwrite >/dev/null
  aws_in ssm put-parameter --name /aiops/target/usage-service/db-max-pool-size --value 4 --type String --overwrite >/dev/null
  for i in $(seq 1 20); do
    aws_in sqs send-message --queue-url http://localhost:4566/000000000000/model-usage-events --message-body "m$i" >/dev/null
  done
  sleep 6 # 비동기 flush 주기(SSM 5 s) 이후
  snapshot "$mode" after-writes ""
  docker restart "$NAME" >/dev/null
  secs=$(wait_healthy)
  snapshot "$mode" after-graceful-restart "$secs"
  # 다시 쓰고 곧바로 강제 종료(SIGKILL): flush 이전 구간
  aws_in ssm put-parameter --name /aiops/target/usage-service/db-max-pool-size --value 5 --type String --overwrite >/dev/null
  for i in $(seq 21 25); do
    aws_in sqs send-message --queue-url http://localhost:4566/000000000000/model-usage-events --message-body "m$i" >/dev/null
  done
  snapshot "$mode" before-kill ""
  docker kill "$NAME" >/dev/null
  docker start "$NAME" >/dev/null
  secs=$(wait_healthy)
  snapshot "$mode" after-sigkill-restart "$secs"
  docker rm -f "$NAME" >/dev/null
  [[ -n $volume ]] && docker volume rm -f nrv-floci-data >/dev/null || true
}

run_mode memory ""
run_mode hybrid volume
run_mode persistent volume
run_mode wal volume
