#!/bin/sh
# 재현 순서 (저장소 루트에서). 선행: make up 또는 make intel-db, aiops-intelligence-db-1 가동
set -eu
D=docs/evidence/2026-12-09/read-only-role
sh $D/before-bypass.sh                         # 변경 전 구조: 소유자 계정은 세션 옵션 해제 가능
docker exec aiops-intelligence-db-1 mkdir -p /intelligence-db   # 마운트 없는 기존 컨테이너용
docker cp infra/intelligence-db/provision-reader.sql infra/intelligence-db/provision-reader.sh aiops-intelligence-db-1:/intelligence-db/
for _ in 1 2; do docker exec -e INTELLIGENCE_READER_PASSWORD=intelligence_reader aiops-intelligence-db-1 sh /intelligence-db/provision-reader.sh; done
sh $D/negative-tests.sh                        # 권한 경계 시험
sh $D/future-schema-test.sh                    # 역할 생성 뒤 스키마
docker compose -p aiops -f infra/compose.yaml up -d --no-deps --build --wait intelligence-api
make kpi DAYS=3650 ALL=1
curl -s -H 'Authorization: Bearer local-intelligence-token' 'http://127.0.0.1:8093/v1/kpi?all_experiments=true&days=3650'
(cd intelligence && uv run pytest -m integration tests/integration/test_postgres_incident_reader.py -q)
