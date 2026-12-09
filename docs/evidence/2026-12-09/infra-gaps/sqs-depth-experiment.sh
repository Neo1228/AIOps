#!/usr/bin/env bash
# EXP-0093 SQS 적체 시험: 소비 계약을 위반하는 메시지 N건을 주입해 (소비 큐 적체 -> DLQ 이동)을 관찰하고 큐를 비운다.
# 사용: docs/evidence/2026-12-09/infra-gaps/sqs-depth-experiment.sh [N=20] [SECONDS=330]
# 선행: make up (floci, usage-service 소비 중). Floci는 자격 증명 값을 검증하지 않는다.
set -u
N=${1:-20}; DURATION=${2:-330}
FLOCI=http://127.0.0.1:4566; PROM=http://127.0.0.1:19090
MAIN=model-usage-events; DLQ=model-usage-events-dlq
sqs() { # Action 'k=v&...'
  curl -s -X POST "$FLOCI/" \
    -H 'Authorization: AWS4-HMAC-SHA256 Credential=test/20261209/us-east-1/sqs/aws4_request, SignedHeaders=host, Signature=x' \
    -H 'Content-Type: application/x-www-form-urlencoded' -d "Action=$1&Version=2012-11-05&$2"
}
attr() { # queue name -> "visible in_flight"
  sqs GetQueueAttributes "QueueUrl=$FLOCI/000000000000/$1&AttributeName.1=ApproximateNumberOfMessages&AttributeName.2=ApproximateNumberOfMessagesNotVisible" \
    | python3 -c "import re,sys; t=sys.stdin.read(); g=lambda n: re.search('<Name>'+n+r'</Name><Value>(\d+)',t).group(1); print(g('ApproximateNumberOfMessages'), g('ApproximateNumberOfMessagesNotVisible'))"
}
prom() { # queue state -> gauge value or NaN
  curl -s -G "$PROM/api/v1/query" --data-urlencode "query=max(aiops_sqs_queue_messages{messaging_destination_name=\"$1\",state=\"$2\"})" \
    | python3 -c "import json,sys; r=json.load(sys.stdin)['data']['result']; print(r[0]['value'][1] if r else 'none')"
}
purge() { sqs PurgeQueue "QueueUrl=$FLOCI/000000000000/$1" >/dev/null; }
trap 'purge $MAIN; purge $DLQ; echo "# purged both queues: main=$(attr $MAIN) dlq=$(attr $DLQ)"' EXIT # 시험 후 큐 비움(정리)
purge $MAIN; purge $DLQ
echo "# baseline main=$(attr $MAIN) dlq=$(attr $DLQ) (visible in_flight)"
for i in $(seq 1 "$N"); do
  sqs SendMessage "QueueUrl=$FLOCI/000000000000/$MAIN&MessageBody=%7B%22poison%22%3A$i%7D" >/dev/null
done
echo "# sent $N poison messages at $(date -u +%FT%TZ)"
printf 'elapsed_s\tmain_visible\tmain_in_flight\tdlq_visible\tdlq_in_flight\tprom_main_visible\tprom_main_in_flight\tprom_dlq_visible\n'
start=$(date +%s)
while [ $(( $(date +%s) - start )) -lt "$DURATION" ]; do
  m=$(attr $MAIN); d=$(attr $DLQ)
  read -r mv mi <<<"$m"; read -r dv di <<<"$d"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(( $(date +%s) - start ))" "$mv" "$mi" "$dv" "$di" \
    "$(prom $MAIN visible)" "$(prom $MAIN in_flight)" "$(prom $DLQ visible)"
  sleep 10
done
echo "# alert state at end: $(curl -s "$PROM/api/v1/query" --data-urlencode 'query=ALERTS{alertname="SqsDeadLetterQueueNotEmpty"}' | python3 -c "import json,sys; print([r['metric']['alertstate'] for r in json.load(sys.stdin)['data']['result']])")"
