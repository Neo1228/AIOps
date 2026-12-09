#!/bin/sh
# 변경 전 구조 시험: 소유자 계정(이전 API 접속 계정)으로 세션 읽기 전용 옵션을 켜고 연결한 뒤 같은 연결에서 해제. 트랜잭션은 ROLLBACK(데이터 무변경).
docker exec -i -e PGOPTIONS="-cdefault_transaction_read_only=on" aiops-intelligence-db-1 psql -X -q -U intelligence -d intelligence 2>&1 <<'SQL' | grep -v "collation\|^DETAIL\|^HINT"
SHOW default_transaction_read_only;
BEGIN;
INSERT INTO public.observation_run (run_id, started_at) VALUES ('before-bypass', now());
ROLLBACK;
SET default_transaction_read_only = off;
BEGIN;
INSERT INTO public.observation_run (run_id, started_at) VALUES ('before-bypass', now());
SELECT count(*) AS inserted_in_tx FROM public.observation_run WHERE run_id='before-bypass';
ROLLBACK;
SELECT count(*) AS remaining FROM public.observation_run WHERE run_id='before-bypass';
SELECT rolname, rolsuper FROM pg_roles WHERE rolname IN ('intelligence','intelligence_reader') ORDER BY 1;
SQL
