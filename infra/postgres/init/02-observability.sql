-- DB 관측: pg_stat_statements, postgres_exporter 계정 (ADR-0050)
-- 최초 기동 1회 실행. 기존 볼륨은 README의 수동 적용 절차 사용.

CREATE USER metrics WITH PASSWORD 'metrics';
GRANT pg_monitor TO metrics;
GRANT CONNECT ON DATABASE chat TO metrics;
GRANT CONNECT ON DATABASE orchestrator TO metrics;
GRANT CONNECT ON DATABASE usage TO metrics;

\c chat
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

\c orchestrator
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

\c usage
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
