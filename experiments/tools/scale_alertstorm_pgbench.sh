#!/usr/bin/env bash
# EXP-0113: 수신 트랜잭션의 PostgreSQL 자체 한계 측정 (클라이언트·포트 포워딩 영향 제거).
# 일회용 pgvector/pg17 컨테이너(-m 1g --cpus 4) 안에서 pgbench(unix socket)로 수신 SQL을 실행한다.
#   single: 알림 1건 = 트랜잭션 1개 (event + evidence + alert + 그룹 작업 UPSERT, 현행 `Watch._emit` 형태)
#   batch : 100건 = 트랜잭션 1개 (같은 테이블, 그룹별 집계 UPSERT, 제안 변형)
# 그룹 키 분포: zipf(s=1.2) 120개 그룹 — Azure 상위 app 점유율(27·17·15·7·6 %)과 유사한 쏠림 (dataset-summary.json).
# 사용: bash experiments/tools/scale_alertstorm_pgbench.sh <out_dir> <rate...>   (rate 0 = 속도 제한 없음)
set -u
out="${1:?out dir}"; shift
rates=("$@")
name=nrv-alertstorm-pgb
mkdir -p "$out"
docker rm -f "$name" >/dev/null 2>&1
docker run -d --rm --name "$name" -m 1g --cpus 4 --shm-size 256m -e POSTGRES_PASSWORD=scale \
  -p 127.0.0.1:55435:5432 pgvector/pgvector:pg17 -c max_connections=200 -c shared_buffers=256MB \
  -c track_io_timing=on >/dev/null
for _ in $(seq 60); do docker exec "$name" pg_isready -U postgres 2>/dev/null | grep -q accepting && break; sleep 1; done
sleep 2
cleanup() { docker rm -f "$name" >/dev/null 2>&1; }
trap cleanup EXIT
INTELLIGENCE_DATABASE_URL="postgresql://postgres:scale@127.0.0.1:55435/postgres" \
  uv run --project intelligence python - <<'PY'
import os, psycopg
from incident_intelligence.persistence.schema_migrator import migrate
c = psycopg.connect(os.environ["INTELLIGENCE_DATABASE_URL"], autocommit=True)
migrate(c)
c.execute("INSERT INTO observation_run (run_id, started_at) VALUES ('scale-storm', now())")
c.execute("CREATE SEQUENCE scale_seq")
PY
cat > /tmp/pgb-single.sql <<'SQL'
\set g random_zipfian(1, 120, 1.2)
\set code random(0, 1)
SELECT gen_random_uuid() AS eid, nextval('scale_seq') AS n, 'ms-' || :g AS svc, 'g' || :g || '-' || :code || '@w0' AS gk \gset
BEGIN;
INSERT INTO event (event_id, run_id, source, observed_at, service, logger, level, error_code, category, message)
VALUES (':eid', 'scale-storm', 'watch/' || :n, now(), ':svc', 'monitoring.watch', 'WARN', 'ANOMALY_LATENCY', 'SYSTEM_FAILURE', 'latency anomaly on ' || ':svc') ON CONFLICT DO NOTHING;
INSERT INTO event_evidence (event_id, run_id, kind, candidate_service, candidate_operation, candidate_error_type, metric_signals, processing_ms, collected_at)
VALUES (':eid', 'scale-storm', 'METRIC', ':svc', 'anomaly', 'latency', '[{"kind":"anomaly","service":"x","location":"p","series":"s","value":1.0}]'::jsonb, 0, now()) ON CONFLICT DO NOTHING;
INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, first_sent_at, received_at)
VALUES ('scale-storm/' || :n, ':gk', ':eid', 'fp-' || ':gk', now(), now(), now()) ON CONFLICT (alert_key) DO NOTHING;
INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at)
VALUES (':gk', 'PENDING', 1, now(), now(), now())
ON CONFLICT (group_key) DO UPDATE SET alert_count = alert_group_job.alert_count + 1,
  status = CASE WHEN alert_group_job.status = 'DONE' THEN 'PENDING' ELSE alert_group_job.status END,
  updated_at = EXCLUDED.updated_at;
COMMIT;
SQL
cat > /tmp/pgb-batch.sql <<'SQL'
SELECT nextval('scale_seq') AS n \gset
BEGIN;
WITH src AS (
  SELECT gen_random_uuid() AS eid, :n * 1000 + s AS k,
         'ms-' || (1 + (floor(120 * power(random(), 3)))::int) AS svc
  FROM generate_series(1, 100) s
), ev AS (
  INSERT INTO event (event_id, run_id, source, observed_at, service, logger, level, error_code, category, message)
  SELECT eid, 'scale-storm', 'watch/' || k, now(), svc, 'monitoring.watch', 'WARN', 'ANOMALY_LATENCY', 'SYSTEM_FAILURE', 'latency anomaly on ' || svc FROM src
  ON CONFLICT DO NOTHING RETURNING 1
), evd AS (
  INSERT INTO event_evidence (event_id, run_id, kind, candidate_service, candidate_operation, candidate_error_type, metric_signals, processing_ms, collected_at)
  SELECT eid, 'scale-storm', 'METRIC', svc, 'anomaly', 'latency', '[{"kind":"anomaly","service":"x","location":"p","series":"s","value":1.0}]'::jsonb, 0, now() FROM src
  ON CONFLICT DO NOTHING RETURNING 1
), al AS (
  INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, first_sent_at, received_at)
  SELECT 'scale-storm/' || k, 'g' || svc || '@w0', eid, 'fp-' || svc, now(), now(), now() FROM src
  ON CONFLICT (alert_key) DO NOTHING RETURNING group_key
), cnt AS (SELECT group_key, count(*)::int AS c FROM al GROUP BY 1)
INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at)
SELECT group_key, 'PENDING', c, now(), now(), now() FROM cnt ORDER BY group_key
ON CONFLICT (group_key) DO UPDATE SET alert_count = alert_group_job.alert_count + EXCLUDED.alert_count,
  status = CASE WHEN alert_group_job.status = 'DONE' THEN 'PENDING' ELSE alert_group_job.status END,
  updated_at = EXCLUDED.updated_at;
COMMIT;
SQL
docker cp /tmp/pgb-single.sql "$name":/tmp/pgb-single.sql
docker cp /tmp/pgb-batch.sql "$name":/tmp/pgb-batch.sql
psqlq() { docker exec "$name" psql -U postgres -At -c "$1"; }
for variant in ${VARIANTS:-single batch}; do
  for rate in "${rates[@]}"; do
    tag="pgbench-$variant-r$rate"
    psqlq "TRUNCATE alert_judgment, alert_analysis, alert_incident, alert_dead_letter, alert, alert_group_job, event_evidence, event RESTART IDENTITY CASCADE" >/dev/null
    psqlq "INSERT INTO observation_run (run_id, started_at) VALUES ('scale-storm', now()) ON CONFLICT DO NOTHING" >/dev/null
    psqlq "SELECT pg_stat_reset()" >/dev/null
    if [ "$variant" = batch ]; then tx_rate=$(( rate / 100 )); script=/tmp/pgb-batch.sql; else tx_rate=$rate; script=/tmp/pgb-single.sql; fi
    rate_args=(); [ "$rate" != 0 ] && rate_args=(-R "$tx_rate")
    echo "== $tag $(date +%T) load=$(uptime | sed 's/.*averages: //')"
    docker stats --format '{{.CPUPerc}}|{{.MemUsage}}' "$name" > "$out/$tag.stats" 2>/dev/null &
    spid=$!
    (while true; do psqlq "SELECT now(), (SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock'), (SELECT n_dead_tup FROM pg_stat_user_tables WHERE relname='alert_group_job'), (SELECT count(*) FROM alert)" >> "$out/$tag.samples" 2>/dev/null; sleep 2; done) &
    wpid=$!
    docker exec "$name" pgbench -U postgres -n -f "$script" -c 32 -j 4 -T 30 ${rate_args[@]+"${rate_args[@]}"} -P 5 --progress-timestamp postgres > "$out/$tag.pgbench" 2>&1
    kill "$spid" "$wpid" 2>/dev/null; wait "$spid" "$wpid" 2>/dev/null
    psqlq "SELECT json_build_object('alerts',(SELECT count(*) FROM alert),'groups',(SELECT count(*) FROM alert_group_job),'dead_job',(SELECT n_dead_tup FROM pg_stat_user_tables WHERE relname='alert_group_job'),'job_upd',(SELECT n_tup_upd FROM pg_stat_user_tables WHERE relname='alert_group_job'),'job_hot_upd',(SELECT n_tup_hot_upd FROM pg_stat_user_tables WHERE relname='alert_group_job'),'wal_bytes',(SELECT wal_bytes FROM pg_stat_wal),'deadlocks',(SELECT deadlocks FROM pg_stat_database WHERE datname='postgres'),'db_bytes',pg_database_size('postgres'),'job_bytes',pg_total_relation_size('alert_group_job'))" > "$out/$tag.json"
    t0=$(python3 -c "import time;print(time.time())"); psqlq "VACUUM (ANALYZE) alert_group_job" >/dev/null
    echo "vacuum_s=$(python3 -c "import time,sys;print(round(time.time()-float(sys.argv[1]),3))" "$t0")" >> "$out/$tag.json.vacuum"
    psqlq "SELECT json_build_object('dead_after',(SELECT n_dead_tup FROM pg_stat_user_tables WHERE relname='alert_group_job'),'job_bytes_after',pg_total_relation_size('alert_group_job'))" >> "$out/$tag.json.vacuum"
  done
done
echo "== done $(date +%T)"
