#!/bin/sh
# 재현: sh docs/evidence/2026-12-09/read-only-role/future-schema-test.sh
R="docker exec -i -e PGPASSWORD=intelligence_reader aiops-intelligence-db-1 psql -X -q -h 127.0.0.1 -U intelligence_reader -d intelligence"
O="docker exec -i aiops-intelligence-db-1 psql -X -q -U intelligence -d intelligence"
f() { grep -v "collation\|^DETAIL\|^HINT"; }
echo "--- owner: create scratch schema + table AFTER role existed"
echo "CREATE SCHEMA p0_rolecheck; CREATE TABLE p0_rolecheck.t (id int); INSERT INTO p0_rolecheck.t VALUES (1),(2);" | $O 2>&1 | f
echo "--- reader: SELECT without any extra GRANT"
echo "SELECT count(*) FROM p0_rolecheck.t;" | $R 2>&1 | f
echo "--- reader: write still denied"
echo "INSERT INTO p0_rolecheck.t VALUES (3);" | $R 2>&1 | f
echo "--- owner: add table to existing schema later"
echo "CREATE TABLE p0_rolecheck.t2 (id int);" | $O 2>&1 | f
echo "SELECT count(*) FROM p0_rolecheck.t2;" | $R 2>&1 | f
echo "--- owner: drop scratch schema"
echo "DROP SCHEMA p0_rolecheck CASCADE;" | $O 2>&1 | f
echo "SELECT count(*) FROM pg_namespace WHERE nspname='p0_rolecheck';" | $O 2>&1 | f
