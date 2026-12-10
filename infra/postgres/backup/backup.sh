#!/usr/bin/env bash
# PostgreSQL 논리 백업. 실행 중 서버 필요 (ADR-0055, ADR-0059, ADR-0075)
# BACKUP_DIR은 Docker VM 디스크 밖(호스트 bind mount)이어야 VM·Docker 상태 삭제 뒤에도 살아남는다
set -euo pipefail
umask 077

host="${PGHOST:-postgres}"
port="${PGPORT:-5432}"
user="${PGUSER:-postgres}"
export PGPASSWORD="${PGPASSWORD:-postgres}"
base="${BACKUP_DIR:-/backups}"
set_name="${BACKUP_SET:-}"
root="${base}${set_name:+/${set_name}}"
keep="${BACKUP_KEEP:-7}"
databases="${BACKUP_DATABASES:-chat orchestrator usage}"
public_key="${AGE_PUBLIC_KEY:?AGE_PUBLIC_KEY required}"
identity="${AGE_IDENTITY_FILE:-/keys/age.key}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="${root}/${timestamp}"
lock="${root}/.backup.flock"
partial=""

mkdir -p "$root"
chmod 700 "$base" "$root"
# 잠금 파일은 삭제하지 않는다. bind mount에서 같은 inode를 공유해야 한다.
exec 9>>"$lock"
if ! flock -n 9; then
  echo "backup: cannot acquire set lock: ${lock}" >&2
  exit 1
fi
cleanup() {
  [[ -z "$partial" ]] || rm -rf -- "$partial" 9>&-
}
trap cleanup EXIT
partial="$(exec 9>&-; mktemp -d "${root}/.tmp-${timestamp}.XXXXXX")"
manifest="${partial}/manifest.json"
printf '{"set":"%s","started_at":"%s","host":"%s","databases":[' \
  "$set_name" "$(exec 9>&-; date -u +%Y-%m-%dT%H:%M:%SZ)" "$host" >"$manifest"
first=1
for db in $databases; do
  file="${partial}/${db}.dump.age"
  started="$(exec 9>&-; date -u +%Y-%m-%dT%H:%M:%SZ)"
  # 백업 프로세스가 SIGKILL로 끝나면 자식이 잠금을 붙잡지 않도록 닫는다.
  pg_dump -h "$host" -p "$port" -U "$user" --no-owner --no-privileges \
    -Fc "$db" 9>&- | age -r "$public_key" -o "$file" 9>&-
  # 개인 키가 있으면 복호화·아카이브 목차 읽기로 파일 무결성 확인
  if [[ -r "$identity" ]]; then
    # pg_restore -l은 목차만 읽고 끝나므로 나머지를 비워 age가 SIGPIPE로 실패하지 않게 한다
    age -d -i "$identity" "$file" 9>&- | {
      pg_restore -l >/dev/null; rc=$?; cat >/dev/null; exit "$rc"
    } 9>&-
  fi
  finished="$(exec 9>&-; date -u +%Y-%m-%dT%H:%M:%SZ)"
  size="$(exec 9>&-; wc -c <"$file" | tr -d ' ')"
  sha="$(exec 9>&-; sha256sum "$file" | awk '{print $1}')"
  if [[ "$first" -eq 1 ]]; then first=0; else printf ',' >>"$manifest"; fi
  printf '{"database":"%s","file":"%s","started_at":"%s","finished_at":"%s","size_bytes":%s,"sha256":"%s"}' \
    "$db" "$(exec 9>&-; basename "$file")" "$started" "$finished" "$size" "$sha" >>"$manifest"
done
printf '],"finished_at":"%s"}\n' "$(exec 9>&-; date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$manifest"

# 완성 뒤에만 공개: 복원 검증·exporter는 미완성 백업을 보지 못한다
if [[ -e "$target" || -L "$target" ]]; then
  echo "backup: backup already exists: ${target}" >&2
  exit 1
fi
sync 9>&-
mv "$partial" "$target"
partial=""

for dir in "${root}"/*; do
  [[ -d "$dir" ]] && basename "$dir"
done | sort -r | tail -n +"$((keep + 1))" \
  | while read -r old; do rm -rf "${root:?}/${old}"; done

echo "backup=${target} keep=${keep}"
