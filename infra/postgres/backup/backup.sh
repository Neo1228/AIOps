#!/usr/bin/env bash
# PostgreSQL 논리 백업. 실행 중 postgres 필요 (ADR-0055)
set -euo pipefail

host="${PGHOST:-postgres}"
port="${PGPORT:-5432}"
user="${PGUSER:-postgres}"
export PGPASSWORD="${PGPASSWORD:-postgres}"
root="${BACKUP_DIR:-/backups}"
keep="${BACKUP_KEEP:-7}"
databases="${BACKUP_DATABASES:-chat orchestrator usage}"
public_key="${AGE_PUBLIC_KEY:?AGE_PUBLIC_KEY required}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="${root}/${timestamp}"

mkdir -p "$target"
manifest="${target}/manifest.json"
printf '{"started_at":"%s","host":"%s","databases":[' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$host" >"$manifest"
first=1
for db in $databases; do
  file="${target}/${db}.dump.age"
  started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  pg_dump -h "$host" -p "$port" -U "$user" --no-owner --no-privileges \
    -Fc "$db" | age -r "$public_key" -o "$file"
  finished="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  size="$(wc -c <"$file" | tr -d ' ')"
  sha="$(sha256sum "$file" | awk '{print $1}')"
  if [[ "$first" -eq 1 ]]; then first=0; else printf ',' >>"$manifest"; fi
  printf '{"database":"%s","file":"%s","started_at":"%s","finished_at":"%s","size_bytes":%s,"sha256":"%s"}' \
    "$db" "$(basename "$file")" "$started" "$finished" "$size" "$sha" >>"$manifest"
done
printf '],"finished_at":"%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$manifest"

for dir in "${root}"/*; do
  [[ -d "$dir" ]] && basename "$dir"
done | sort -r | tail -n +"$((keep + 1))" \
  | while read -r old; do rm -rf "${root:?}/${old}"; done

echo "backup=${target} keep=${keep}"
