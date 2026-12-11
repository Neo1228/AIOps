#!/usr/bin/env bash
# EXP-0109 측정 3: 호스트 기본 백업 경로와 다른 파일 시스템(APFS 디스크 이미지)에 사본 + 별도 키 보관 볼륨(암호화 이미지)으로 복원.
# - 매체 A: 두 번째 수신자 전용으로 재암호화한 암호문 사본(+ restic 저장소). 매체 B: 두 번째 age 개인 키(AES-256 암호화 이미지)
# - 기본 키(~/.aiops/age.key)는 재암호화 단계에서만 읽기 전용으로 쓰고, 복원 경로에는 쓰지 않는다
# - 기본 백업 디렉터리는 읽기 전용으로만 사용, 수정 0건
# - 컨테이너는 디스크 이미지 마운트 지점을 직접 bind하지 않는다(Colima virtiofs가 마운트 지점을 일관되게 반영하지 않음, 측정 3의 관측).
#   호스트에서 일반 디렉터리(stage-*)와 디스크 이미지 사이를 복사한다.
# 사용: bash experiments/tools/negative_review_second_medium.sh <출력 디렉터리>
set -euo pipefail

OUT=${1:?출력 디렉터리}
mkdir -p "$OUT"
LOG="$OUT/second-medium.log"
exec > >(tee "$LOG") 2>&1

BACKUPS=${AIOPS_BACKUP_DIR:-$HOME/.local/state/aiops/backups}
WORK=$HOME/.local/state/aiops-nrv-medium # 홈 아래여야 Colima virtiofs에서 보인다
IMG=aiops-postgres-backup:latest
PG=nrv-pg
t() { date +%s.%N; }
elapsed() { awk -v a="$1" -v b="$(t)" 'BEGIN{printf "%.3f", b-a}'; }
detach() {
  for _ in 1 2 3; do hdiutil detach "$1" >/dev/null 2>&1 && return 0; sleep 1; done
  hdiutil detach "$1" -force >/dev/null 2>&1 || true
}
cleanup() {
  for m in mnt-a mnt-b rec-a rec-b; do detach "$WORK/$m"; done
  docker exec "$PG" psql -U postgres -c 'DROP DATABASE IF EXISTS restored' -c 'DROP DATABASE IF EXISTS baseline' >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

rm -rf "$WORK"
mkdir -p "$WORK"/{mnt-a,mnt-b,rec-a,rec-b,stage-a,stage-b,stage-restic,restore-out}
chmod 700 "$WORK"
PASS=$(openssl rand -hex 24)
printf '%s' "$PASS" >"$WORK/passphrase"; chmod 600 "$WORK/passphrase"

latest() { find "$BACKUPS/$1" -mindepth 1 -maxdepth 1 -not -name ".*" -exec basename {} \; | sort | tail -1; }
IDB=$(latest intelligence-db); CHAT=$(latest postgres)
echo "source sets: intelligence-db/$IDB postgres/$CHAT"

echo "== 1. 매체 생성: A(APFS 300 MB), B(APFS 20 MB, AES-256 이미지)"
s=$(t); hdiutil create -size 300m -fs APFS -volname NRV-MEDIUM-A -type SPARSE "$WORK/mediumA" >/dev/null 2>&1; echo "create A $(elapsed "$s") s"
s=$(t); hdiutil create -size 20m -fs APFS -volname NRV-VAULT -type SPARSE -encryption AES-256 -stdinpass "$WORK/vaultB" <"$WORK/passphrase" >/dev/null 2>&1; echo "create B $(elapsed "$s") s"
hdiutil attach "$WORK/mediumA.sparseimage" -mountpoint "$WORK/mnt-a" -nobrowse >/dev/null 2>&1
hdiutil attach "$WORK/vaultB.sparseimage" -mountpoint "$WORK/mnt-b" -nobrowse -stdinpass <"$WORK/passphrase" >/dev/null 2>&1
mount | grep -E "mnt-(a|b)" | sed "s#$HOME#~#"
echo "source (default backup dir) filesystem:"; df -h "$BACKUPS" | tail -1 | awk '{print $1, $9}' | sed "s#$HOME#~#"

echo "== 2. 두 번째 age 키쌍 생성(일반 디렉터리), 개인 키는 매체 B에만 남긴다"
docker run --rm --entrypoint sh -v "$WORK/stage-b:/vault" "$IMG" -c 'umask 077; age-keygen -o /vault/age2.key 2>/dev/null; age-keygen -y /vault/age2.key >/vault/age2.pub'
PUB2=$(cat "$WORK/stage-b/age2.pub"); echo "recipient2: ${PUB2:0:12}…"
cp "$WORK/stage-b/age2.key" "$WORK/mnt-b/age2.key"; chmod 600 "$WORK/mnt-b/age2.key"
rm -f "$WORK/stage-b/age2.key"
ls "$WORK/mnt-b"

echo "== 3. 최신 백업을 기본 키로 복호화해 두 번째 수신자 전용으로 재암호화(기본 키는 읽기 전용 마운트), 매체 A에 기록"
s=$(t)
for spec in "intelligence-db/$IDB/intelligence" "postgres/$CHAT/chat"; do
  dir=${spec%/*}; name=${spec##*/}
  mkdir -p "$WORK/stage-a/$dir"
  docker run --rm --entrypoint sh -e PUB2="$PUB2" -v "$BACKUPS:/b:ro" -v "$HOME/.aiops/age.key:/k1/age.key:ro" -v "$WORK/stage-a:/a" "$IMG" \
    -c "age -d -i /k1/age.key /b/$dir/$name.dump.age 2>/dev/null | age -r \"\$PUB2\" -o /a/$dir/$name.dump.age 2>/dev/null"
  cp "$BACKUPS/$dir/manifest.json" "$WORK/stage-a/$dir/manifest.json"
done
echo "reencrypt $(elapsed "$s") s"
( cd "$WORK/stage-a" && find . -type f -name '*.age' -exec shasum -a 256 {} \; ) >"$WORK/stage-a/SHA256SUMS"
s=$(t); cp -R "$WORK/stage-a/." "$WORK/mnt-a/"; echo "copy to medium A $(elapsed "$s") s"
du -sk "$WORK/mnt-a" | awk '{print "medium A KiB:", $1}'

echo "== 4. restic 저장소(같은 암호문, 별도 암호): init, backup, check --read-data, restore 비교"
printf '%s' "$PASS" >"$WORK/restic-pass"
restic() { docker run --rm -v "$WORK/stage-a:/data:ro" -v "$WORK/stage-restic:/repo" -v "$WORK/restore-out:/restore" -v "$WORK/restic-pass:/pw:ro" -e RESTIC_PASSWORD_FILE=/pw restic/restic:0.18.0 -r /repo "$@"; }
s=$(t); restic init >/dev/null 2>&1; echo "restic init $(elapsed "$s") s"
s=$(t); restic backup /data --tag nrv 2>&1 | grep -E "Added|snapshot .* saved"; echo "restic backup $(elapsed "$s") s"
s=$(t); restic check --read-data 2>&1 | tail -1; echo "restic check --read-data $(elapsed "$s") s"
s=$(t); restic restore latest --target /restore >/dev/null 2>&1; echo "restic restore $(elapsed "$s") s"
if diff <(cd "$WORK/stage-a" && find . -type f | sort | xargs shasum -a 256) <(cd "$WORK/restore-out/data" && find . -type f | sort | xargs shasum -a 256); then echo "restic restore sha256: identical"; else echo "restic restore sha256: DIFFER"; fi
cp -R "$WORK/stage-restic" "$WORK/mnt-a/restic-repo"
rm -rf "$WORK/stage-a" "$WORK/stage-restic" "$WORK/restore-out" "$WORK/stage-b"; mkdir -p "$WORK/stage-a" "$WORK/stage-b"

echo "== 5. 분리·재연결: 두 매체를 떼고(기본 백업 경로·기본 키 접근 없이) 새 마운트 지점에 붙인다"
sync
detach "$WORK/mnt-a"; detach "$WORK/mnt-b"
hdiutil info | grep -c NRV-MEDIUM-A | awk '{print "medium A attached after detach:", $1}' || true
s=$(t)
echo "--- 음성 대조: 틀린 암호로 매체 B 연결"
if hdiutil attach "$WORK/vaultB.sparseimage" -mountpoint "$WORK/rec-b" -nobrowse -stdinpass <<<"wrong-passphrase" >/dev/null 2>&1; then echo "UNEXPECTED: wrong passphrase accepted"; detach "$WORK/rec-b"; else echo "wrong passphrase rejected"; fi
hdiutil attach "$WORK/mediumA.sparseimage" -mountpoint "$WORK/rec-a" -nobrowse -readonly >/dev/null 2>&1
hdiutil attach "$WORK/vaultB.sparseimage" -mountpoint "$WORK/rec-b" -nobrowse -readonly -stdinpass <"$WORK/passphrase" >/dev/null 2>&1
echo "reattach $(elapsed "$s") s"
cp -R "$WORK/rec-a/intelligence-db" "$WORK/stage-a/"; cp -R "$WORK/rec-a/postgres" "$WORK/stage-a/"; cp "$WORK/rec-a/SHA256SUMS" "$WORK/stage-a/" 2>/dev/null || true
cp "$WORK/rec-b/age2.key" "$WORK/stage-b/age2.key"
(cd "$WORK/stage-a" && find . -type f -name '*.age' -exec shasum -a 256 {} \; | diff - <(cd "$WORK/rec-a" && find . -type f -name '*.age' -not -path './restic-repo/*' -exec shasum -a 256 {} \;) >/dev/null && echo "medium A files identical after reattach") || true

echo "== 6. 매체 A + 매체 B 키만으로 일회용 PostgreSQL에 복원, 기본 경로·기본 키 복원과 table·행 수 비교"
COUNT_SQL="SELECT table_schema||'.'||table_name, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text FROM information_schema.tables WHERE table_type='BASE TABLE' AND table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1"
docker exec "$PG" psql -U postgres -c 'DROP DATABASE IF EXISTS restored' -c 'DROP DATABASE IF EXISTS baseline' -c 'CREATE DATABASE restored' -c 'CREATE DATABASE baseline' >/dev/null 2>&1
s=$(t)
docker run --rm -i --network "container:$PG" --entrypoint sh -e PGPASSWORD=nrv -v "$WORK/stage-a:/a:ro" -v "$WORK/stage-b:/vault:ro" "$IMG" \
  -c "age -d -i /vault/age2.key /a/intelligence-db/$IDB/intelligence.dump.age 2>/dev/null | pg_restore -h localhost -U postgres -d restored --no-owner --no-privileges --exit-on-error" 2>"$OUT/second-medium-restore-restored.err" || echo "restore from medium A exit=$?"
echo "restore from medium A + vault key: $(elapsed "$s") s"
s=$(t)
docker run --rm -i --network "container:$PG" --entrypoint sh -e PGPASSWORD=nrv -v "$BACKUPS:/b:ro" -v "$HOME/.aiops/age.key:/k1/age.key:ro" "$IMG" \
  -c "age -d -i /k1/age.key /b/intelligence-db/$IDB/intelligence.dump.age 2>/dev/null | pg_restore -h localhost -U postgres -d baseline --no-owner --no-privileges --exit-on-error" 2>"$OUT/second-medium-restore-baseline.err" || echo "baseline restore exit=$?"
echo "baseline restore from default path + host key: $(elapsed "$s") s"
docker exec "$PG" psql -U postgres -d restored -At -F ' ' -c "$COUNT_SQL" >"$WORK/restored.counts"
docker exec "$PG" psql -U postgres -d baseline -At -F ' ' -c "$COUNT_SQL" >"$WORK/baseline.counts"
awk '{t++; r+=$2} END{print "restored: tables="t" rows="r}' "$WORK/restored.counts"
awk '{t++; r+=$2} END{print "baseline: tables="t" rows="r}' "$WORK/baseline.counts"
if diff -q "$WORK/restored.counts" "$WORK/baseline.counts" >/dev/null; then echo "per-table counts: identical"; else echo "per-table counts: DIFFER"; fi
cp "$WORK/restored.counts" "$OUT/second-medium-table-counts.tsv"

echo "== 7. 음성 대조: 매체 B 키로 기본 키 암호문 복호화 시도 (실패해야 함)"
(docker run --rm --entrypoint sh -v "$BACKUPS:/b:ro" -v "$WORK/stage-b:/vault:ro" "$IMG" -c "age -d -i /vault/age2.key /b/intelligence-db/$IDB/intelligence.dump.age >/dev/null" 2>&1 || true) | grep -v "pq-warning" | head -2
echo "== 8. restic 저장소 복원(재연결한 매체 A에서)"
cp -R "$WORK/rec-a/restic-repo" "$WORK/stage-restic"; mkdir -p "$WORK/restore-out"
s=$(t); restic check --read-data 2>&1 | tail -1; echo "restic check after reattach $(elapsed "$s") s"
echo "done"
