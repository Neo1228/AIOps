#!/usr/bin/env bash
# 최신 논리 백업의 복원 검증. 임시 DB를 만들고 table 수를 비교한다 (ADR-0055)
set -euo pipefail

host="${PGHOST:-postgres}"
port="${PGPORT:-5432}"
user="${PGUSER:-postgres}"
export PGPASSWORD="${PGPASSWORD:-postgres}"
root="${BACKUP_DIR:-/backups}"
db="${RESTORE_CHECK_DB:-chat}"
latest="$(for dir in "$root"/*; do [[ -d "$dir" ]] && echo "$dir"; done | sort | tail -1)"

if [[ -z "${latest}" || ! -f "${latest}/${db}.dump" ]]; then
  echo "restore-check: backup not found for ${db}" >&2
  exit 2
fi

temp="restore_check_$(date +%s)"
cleanup() {
  dropdb -h "$host" -p "$port" -U "$user" --if-exists --force "$temp" >/dev/null 2>&1 || true
}
trap cleanup EXIT

createdb -h "$host" -p "$port" -U "$user" "$temp"
pg_restore -h "$host" -p "$port" -U "$user" --no-owner --no-privileges \
  -d "$temp" "${latest}/${db}.dump" >/dev/null

source_tables="$(psql -h "$host" -p "$port" -U "$user" -d "$db" -tAc \
  "SELECT count(*) FROM pg_class WHERE relkind='r' AND relnamespace NOT IN (SELECT oid FROM pg_namespace WHERE nspname='pg_catalog')")"
restored_tables="$(psql -h "$host" -p "$port" -U "$user" -d "$temp" -tAc \
  "SELECT count(*) FROM pg_class WHERE relkind='r' AND relnamespace NOT IN (SELECT oid FROM pg_namespace WHERE nspname='pg_catalog')")"

printf '{"ok":%s,"backup":"%s","database":"%s","temp_database":"%s","source_tables":%s,"restored_tables":%s,"restored_at":"%s"}\n' \
  "$([[ "$source_tables" == "$restored_tables" ]] && echo true || echo false)" \
  "$latest" "$db" "$temp" "$source_tables" "$restored_tables" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)"

[[ "$source_tables" == "$restored_tables" ]]
