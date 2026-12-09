#!/bin/sh
# intelligence_reader 역할 적용 (ADR-0073). 신규 볼륨: /docker-entrypoint-initdb.d 에서 자동 실행.
# 기존 볼륨: docker exec -i -e INTELLIGENCE_READER_PASSWORD=... aiops-intelligence-db-1 sh /intelligence-db/provision-reader.sh
set -eu
here=$(dirname "$0")
[ -f "$here/provision-reader.sql" ] || here=/intelligence-db
psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-intelligence}" -d "${POSTGRES_DB:-intelligence}" \
  -v reader_password="${INTELLIGENCE_READER_PASSWORD:-intelligence_reader}" \
  -f "$here/provision-reader.sql"
