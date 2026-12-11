#!/usr/bin/env bash
# docs/evidence 경로 참조 검사: (1) 추적 문서가 인용한 경로는 존재하거나 ARCHIVE-MANIFEST에 등재 (2) 보관본 sha256 일치
# 사용 (저장소 루트): bash docs/evidence/2026-12-11/repo-hygiene/check-refs.sh
set -u
fail=0; checked=0; archived=0
ARCHIVE="${AIOPS_EVIDENCE_ARCHIVE:-$HOME/.local/state/aiops/evidence-archive}"
refs=$(rg -o --no-filename -g '*.md' -g '*.py' -g '*.sh' -g 'Makefile' 'docs/evidence/[A-Za-z0-9_./-]+' . \
  | sed -E 's/[.,]+$//' | sort -u)
for p in $refs; do
  checked=$((checked+1))
  [ -e "$p" ] && continue
  if grep -qF "\`$p\`" docs/evidence/ARCHIVE-MANIFEST.md; then archived=$((archived+1)); continue; fi
  # 디렉터리 접두(보관된 표본 폴더) 허용
  if grep -qF "\`${p%/}/" docs/evidence/ARCHIVE-MANIFEST.md; then archived=$((archived+1)); continue; fi
  # 글롭·중괄호 목록·생략(...) 표기로 잘린 접두는 실제 파일 또는 manifest 경로의 접두면 허용
  case "$p" in *...*) continue;; esac
  if compgen -G "${p}*" >/dev/null || grep -qF "\`$p" docs/evidence/ARCHIVE-MANIFEST.md; then continue; fi
  echo "DANGLING $p"; fail=$((fail+1))
done
echo "refs=$checked archived_ok=$archived dangling=$fail"
if [ -d "$ARCHIVE" ]; then
  (cd "$ARCHIVE" && shasum -a 256 -c SHA256SUMS 2>&1 | grep -vc ': OK$' | sed 's/^/archive_sha256_not_ok=/')
else echo "archive_dir_absent=$ARCHIVE"; fi
exit $((fail>0))
