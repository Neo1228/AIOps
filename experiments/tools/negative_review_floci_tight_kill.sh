#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2086,SC2164,SC2034,SC2155
# EXP-0109 측정 2 보강: hybrid 저장 모드에서 쓰기 직후 즉시 SIGKILL(flush 주기 5 s 이내). 일회용 컨테이너, 익명 볼륨(rm -v로 제거).
set -euo pipefail
OUT=${1:?출력 디렉터리}
MODES=${2:-"hybrid persistent wal"}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
q=http://localhost:4566/000000000000/model-usage-events
ready='aws ssm get-parameter --name /aiops/target/usage-service/db-max-pool-size >/dev/null 2>&1 && aws sqs get-queue-url --queue-name model-usage-events >/dev/null 2>&1'
: >"$OUT/floci-tight-kill.tsv"
for mode in $MODES; do for i in 1 2 3; do
  docker rm -fv nrv-floci >/dev/null 2>&1 || true
  docker run -d --name nrv-floci --memory 768m -e FLOCI_STORAGE_MODE=$mode -e FLOCI_STORAGE_PERSISTENT_PATH=/app/data \
    -e AWS_ACCESS_KEY_ID=test -e AWS_SECRET_ACCESS_KEY=test -e AWS_DEFAULT_REGION=us-east-1 \
    -v "$ROOT/infra/aws/init/ready.d:/etc/localstack/init/ready.d:ro" -v /app/data floci/floci:2.5.0-compat >/dev/null
  until docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 nrv-floci sh -c "$ready"; do sleep 1; done
  docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 nrv-floci sh -c \
    "aws ssm put-parameter --name /aiops/target/usage-service/db-max-pool-size --value 7 --type String --overwrite >/dev/null; aws sqs send-message --queue-url $q --message-body tight >/dev/null"
  docker kill nrv-floci >/dev/null
  docker start nrv-floci >/dev/null
  until docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 nrv-floci sh -c "$ready"; do sleep 1; done
  p=$(docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 nrv-floci aws ssm get-parameter --name /aiops/target/usage-service/db-max-pool-size --query Parameter.Value --output text)
  m=$(docker exec -e AWS_ENDPOINT_URL=http://localhost:4566 nrv-floci aws sqs get-queue-attributes --queue-url $q --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text)
  printf '%s\ttrial%s\twrite-then-immediate-SIGKILL\tssm_pool_size(written 7)=%s\tmessages(sent 1)=%s\n' "$mode" "$i" "$p" "$m" | tee -a "$OUT/floci-tight-kill.tsv"
done; done
docker rm -fv nrv-floci >/dev/null
