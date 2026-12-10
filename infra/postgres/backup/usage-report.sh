#!/usr/bin/env bash
# 백업 사용량 보고(읽기 전용). 아무것도 삭제·수정하지 않는다 (ADR-0075)
# 사용: usage-report.sh [백업 루트]   환경 변수: AIOPS_BACKUP_DIR, BACKUP_KEEP_NEWEST(기본 28)
# 정리 후보는 수동 승인용 목록이다. 이 스크립트는 후보를 삭제하지 않는다.
set -euo pipefail

root="${1:-${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}}"
keep="${BACKUP_KEEP_NEWEST:-28}"

if ! [[ "$keep" =~ ^[0-9]+$ ]]; then
  echo "usage-report: BACKUP_KEEP_NEWEST must be a non-negative integer: ${keep}" >&2
  exit 2
fi
if [[ ! -d "$root" ]]; then
  echo "usage-report: backup root not found: ${root}" >&2
  exit 1
fi

if stat -c %s / >/dev/null 2>&1; then
  file_size() { stat -c %s "$1"; }
else
  file_size() { stat -f %z "$1"; }
fi

# 디렉터리 안 일반 파일 바이트 합
dir_bytes() {
  local total=0 f s
  while IFS= read -r -d '' f; do
    s="$(file_size "$f")"
    total=$((total + s))
  done < <(find "$1" -type f -print0)
  echo "$total"
}

echo "root: ${root}"
echo "keep_newest: ${keep}"
df -k "$root" | awk 'NR==2 {printf "filesystem: used_kib=%s available_kib=%s capacity=%s\n", $3, $4, $5}'
echo
printf '%-20s %6s %14s  %-17s %-17s\n' set count bytes oldest newest

candidates=()
grand_bytes=0
grand_count=0
tmp_notes=()
while IFS= read -r -d '' set_dir; do
  set_name="$(basename "$set_dir")"
  names=()
  while IFS= read -r name; do
    names+=("$name")
  done < <(find "$set_dir" -mindepth 1 -maxdepth 1 -type d -name '2*' -exec basename {} \; | LC_ALL=C sort)
  count="${#names[@]}"
  bytes=0
  for name in "${names[@]+"${names[@]}"}"; do
    b="$(dir_bytes "${set_dir}/${name}")"
    bytes=$((bytes + b))
  done
  oldest="-"
  newest="-"
  if ((count > 0)); then
    oldest="${names[0]}"
    newest="${names[count - 1]}"
  fi
  printf '%-20s %6d %14d  %-17s %-17s\n' "$set_name" "$count" "$bytes" "$oldest" "$newest"
  grand_bytes=$((grand_bytes + bytes))
  grand_count=$((grand_count + count))
  if ((count > keep)); then
    for ((i = 0; i < count - keep; i++)); do
      b="$(dir_bytes "${set_dir}/${names[i]}")"
      candidates+=("${set_dir}/${names[i]} ${b}")
    done
  fi
  while IFS= read -r -d '' t; do
    tmp_notes+=("$t")
  done < <(find "$set_dir" -mindepth 1 -maxdepth 1 -name '.tmp-*' -print0)
done < <(find "$root" -mindepth 1 -maxdepth 1 -type d -print0 | LC_ALL=C sort -z)

printf '%-20s %6d %14d\n' total "$grand_count" "$grand_bytes"

if ((${#tmp_notes[@]} > 0)); then
  echo
  echo "incomplete (.tmp-*, not counted; may be a running backup):"
  printf '  %s\n' "${tmp_notes[@]}"
fi

echo
if ((${#candidates[@]} == 0)); then
  echo "cleanup candidates (keep newest ${keep} per set): none"
else
  cand_bytes=0
  echo "cleanup candidates (keep newest ${keep} per set) - MANUAL APPROVAL REQUIRED, nothing is deleted:"
  for c in "${candidates[@]}"; do
    printf '  %s  bytes=%s\n' "${c% *}" "${c##* }"
    cand_bytes=$((cand_bytes + ${c##* }))
  done
  echo "candidates: ${#candidates[@]} bytes=${cand_bytes}"
fi
