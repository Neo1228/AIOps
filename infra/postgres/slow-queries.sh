#!/usr/bin/env bash
# pg_stat_statements 상위 쿼리 조회. 실행 중 postgres 컨테이너 필요 (ADR-0050)
set -euo pipefail

container="${POSTGRES_CONTAINER:-aiops-postgres-1}"
limit="${LIMIT:-10}"

for db in chat orchestrator usage; do
  printf '\n== %s ==\n' "$db"
  docker exec "$container" psql -U postgres -d "$db" -P pager=off -c "
    SELECT
      round(total_exec_time::numeric, 2) AS total_ms,
      calls,
      round(mean_exec_time::numeric, 2) AS mean_ms,
      rows,
      left(query, 120) AS query
    FROM pg_stat_statements
    WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
    ORDER BY total_exec_time DESC
    LIMIT ${limit};
  "
done
