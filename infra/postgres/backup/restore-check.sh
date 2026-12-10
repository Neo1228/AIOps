#!/usr/bin/env bash
# 최신 논리 백업의 복원 검증. 임시 DB를 만들고 table 수와 table별 행 수를 비교한다 (ADR-0055, ADR-0075)
# 실제 DB는 덮어쓰지 않는다. 임시 DB는 종료 시 삭제한다.
# RESTORE_CHECK_ROWS_STRICT=1 이면 행 수 불일치도 실패로 본다(기본은 보고만: 원본이 백업 뒤 변경될 수 있다)
set -euo pipefail

host="${PGHOST:-postgres}"
port="${PGPORT:-5432}"
user="${PGUSER:-postgres}"
export PGPASSWORD="${PGPASSWORD:-postgres}"
base="${BACKUP_DIR:-/backups}"
set_name="${BACKUP_SET:-}"
root="${base}${set_name:+/${set_name}}"
db="${RESTORE_CHECK_DB:-chat}"
identity="${AGE_IDENTITY_FILE:-/keys/age.key}"
strict="${RESTORE_CHECK_ROWS_STRICT:-0}"
latest="$(for dir in "$root"/*; do [[ -d "$dir" ]] && echo "$dir"; done | sort | tail -1)"

if [[ -z "${latest}" ]]; then
  echo "restore-check: backup not found for ${db}" >&2
  exit 2
fi

encrypted="${latest}/${db}.dump.age"
legacy="${latest}/${db}.dump"
plain=""
plain_temp=""
created=0
rows_source=""
rows_restored=""
cleanup() {
  [[ -n "$plain_temp" ]] && rm -f -- "$plain_temp"
  [[ -n "$rows_source" ]] && rm -f -- "$rows_source"
  [[ -n "$rows_restored" ]] && rm -f -- "$rows_restored"
  if [[ "$created" -eq 1 ]]; then
    dropdb -h "$host" -p "$port" -U "$user" --if-exists --force "$temp" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
if [[ -f "$encrypted" ]]; then
  plain="$(mktemp "/tmp/${db}.XXXXXX")"
  plain_temp="$plain"
  age -d -i "$identity" -o "$plain" "$encrypted"
elif [[ -f "$legacy" ]]; then
  plain="$legacy"
else
  echo "restore-check: backup not found for ${db}" >&2
  exit 2
fi

temp_token="$(mktemp /tmp/restore-check-db.XXXXXXXXXXXX)"
temp="restore_check_${temp_token##*.}"
rm -f "$temp_token"

table_count_sql="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema')"
# table별 정확한 행 수 (schema 한정 이름 순). query_to_xml로 동적 count(*)
row_count_sql="SELECT n.nspname||'.'||c.relname||'='||(xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', n.nspname, c.relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1"

restore_started="$EPOCHREALTIME"
createdb -h "$host" -p "$port" -U "$user" "$temp"
created=1
pg_restore -h "$host" -p "$port" -U "$user" --no-owner --no-privileges \
  -d "$temp" "$plain" >/dev/null
restore_seconds="$(awk -v s="${restore_started/,/.}" -v e="${EPOCHREALTIME/,/.}" 'BEGIN { printf "%.3f", e - s }')"

source_tables="$(psql -h "$host" -p "$port" -U "$user" -d "$db" -tAc "$table_count_sql")"
restored_tables="$(psql -h "$host" -p "$port" -U "$user" -d "$temp" -tAc "$table_count_sql")"

rows_source="$(mktemp /tmp/rows-source.XXXXXX)"
rows_restored="$(mktemp /tmp/rows-restored.XXXXXX)"
psql -h "$host" -p "$port" -U "$user" -d "$db" -tAc "$row_count_sql" >"$rows_source"
psql -h "$host" -p "$port" -U "$user" -d "$temp" -tAc "$row_count_sql" >"$rows_restored"
sort -o "$rows_source" "$rows_source"
sort -o "$rows_restored" "$rows_restored"
rows_total="$(awk -F= '{ s += $NF } END { print s + 0 }' "$rows_restored")"
# 불일치 table 수: 한쪽에만 있는 줄(table=행수)의 table 이름 고유 개수
row_diffs="$(comm -3 "$rows_source" "$rows_restored" | tr -d '\t' | cut -d= -f1 | sort -u | grep -c . || true)"

tables_ok=false
[[ "$source_tables" == "$restored_tables" ]] && tables_ok=true
rows_ok=false
[[ "$row_diffs" -eq 0 ]] && rows_ok=true
ok=false
if [[ "$tables_ok" == true ]] && { [[ "$rows_ok" == true ]] || [[ "$strict" != 1 ]]; }; then ok=true; fi

printf '{"ok":%s,"backup":"%s","set":"%s","database":"%s","temp_database":"%s","source_tables":%s,"restored_tables":%s,"restored_rows_total":%s,"rows_equal":%s,"row_diff_tables":%s,"restore_seconds":%s,"restored_at":"%s"}\n' \
  "$ok" "$latest" "$set_name" "$db" "$temp" "$source_tables" "$restored_tables" \
  "$rows_total" "$rows_ok" "$row_diffs" "$restore_seconds" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
if [[ "$rows_ok" != true ]]; then
  echo "restore-check: row count differences (source only / restored only, indented):" >&2
  comm -3 "$rows_source" "$rows_restored" >&2 || true
fi

[[ "$ok" == true ]]
