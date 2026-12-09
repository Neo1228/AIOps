#!/usr/bin/env bash
# 대상 시스템(target) AWS 리소스 초기화 (Floci ready 단계 훅). 재실행 안전(멱등).
# - 허용 서비스: SQS, SSM Parameter Store만 (ADR-0002)
# - Floci compat 이미지: aws CLI와 로컬 엔드포인트 사전 설정
# - 새 리소스 추가: 아래 QUEUES 또는 PARAMETERS 배열에 한 줄 추가
set -euo pipefail

: "${AWS_ENDPOINT_URL:=http://localhost:4566}"
: "${AWS_DEFAULT_REGION:=us-east-1}"
: "${AWS_ACCESS_KEY_ID:=test}"
: "${AWS_SECRET_ACCESS_KEY:=test}"
export AWS_ENDPOINT_URL AWS_DEFAULT_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY

# 큐: "<이름> <DLQ 이름 또는 -> <maxReceiveCount> <VisibilityTimeout 초>"
# DLQ는 원본 큐보다 먼저 나열
QUEUES=(
  "model-usage-events-dlq - 0 30"
  "model-usage-events model-usage-events-dlq 5 30"
)

# SSM String 파라미터: "<이름> <값>". 경로 규칙 /aiops/target/<service>/<kebab-key>
# timeout 초기값: docs/guides/design-conventions.md §6 (하위 timeout 합 < 상위 timeout)
PARAMETERS=(
  "/aiops/target/chat-api/agent-orchestrator-read-timeout 100s"
  "/aiops/target/agent-orchestrator/agent-run-timeout 90s"
  "/aiops/target/agent-orchestrator/usage-service-read-timeout 2s"
  "/aiops/target/agent-orchestrator/llm-gateway-read-timeout 12s"
  "/aiops/target/agent-orchestrator/tool-runtime-read-timeout 70s"
  "/aiops/target/llm-gateway/llm-provider-read-timeout 10s"
  "/aiops/target/usage-service/db-max-pool-size 10"
  "/aiops/target/usage-service/reservation-ttl 5m"
)

queue_url() {
  aws sqs get-queue-url --queue-name "$1" --query QueueUrl --output text
}

queue_arn() {
  aws sqs get-queue-attributes --queue-url "$(queue_url "$1")" \
    --attribute-names QueueArn --query Attributes.QueueArn --output text
}

ensure_queue() {
  local name=$1 dlq=$2 max_receive=$3 visibility=$4
  local attributes="{\"VisibilityTimeout\":\"${visibility}\"}"
  if [[ $dlq != "-" ]]; then
    local dlq_arn redrive
    dlq_arn=$(queue_arn "$dlq")
    redrive="{\\\"deadLetterTargetArn\\\":\\\"${dlq_arn}\\\",\\\"maxReceiveCount\\\":\\\"${max_receive}\\\"}"
    attributes="{\"VisibilityTimeout\":\"${visibility}\",\"RedrivePolicy\":\"${redrive}\"}"
  fi
  # create-queue: 같은 이름 존재 시 기존 URL 반환. 속성은 set-queue-attributes로 최신값 보장
  aws sqs create-queue --queue-name "$name" >/dev/null
  aws sqs set-queue-attributes --queue-url "$(queue_url "$name")" --attributes "$attributes"
  echo "sqs queue ready: ${name}"
}

ensure_parameter() {
  local name=$1 value=$2
  # 기존 값이 있으면 유지: 실험 중 put-parameter --overwrite로 바꾼 값을 재시작 시 덮어쓰지 않음
  if aws ssm get-parameter --name "$name" >/dev/null 2>&1; then
    echo "ssm parameter kept: ${name}"
    return
  fi
  aws ssm put-parameter --name "$name" --type String --value "$value" >/dev/null
  echo "ssm parameter created: ${name}=${value}"
}

for entry in "${QUEUES[@]}"; do
  # shellcheck disable=SC2086
  ensure_queue $entry
done

for entry in "${PARAMETERS[@]}"; do
  # shellcheck disable=SC2086
  ensure_parameter $entry
done
