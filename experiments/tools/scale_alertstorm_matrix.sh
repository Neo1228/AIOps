#!/usr/bin/env bash
# EXP-0113 측정 행렬 실행. 각 실행은 일회용 컨테이너·임시 DB를 만들고 지운다.
# 사용: bash experiments/tools/scale_alertstorm_matrix.sh <stage> [out_dir]
set -u
stage="${1:?stage: ladder|batch|broker|chaos|diurnal}"
out="${2:-docs/evidence/2026-12-12/alert-storm}"
run() {
  local name="$1"; shift
  echo "== $name $(date +%T) load=$(uptime | sed 's/.*averages: //')"
  uv run --project intelligence --with numpy --with redis --with confluent-kafka \
    python experiments/tools/scale_alertstorm_run.py run "$@" --out "$out/$name.json" > "$out/$name.log" 2>&1 \
    || echo "FAILED $name (exit $?)"
}
case "$stage" in
  ladder)
    run pg1-r200 --mode pg1 --rate 200 --duration 60
    run pg1-r1000 --mode pg1 --rate 1000 --duration 45
    run pg1-r5000 --mode pg1 --rate 5000 --duration 30 --intake-procs 16
    run pg1-r20000 --mode pg1 --rate 20000 --duration 20 --intake-procs 16 --drain-limit 120
    ;;
  batch)
    run pgb-r1000 --mode pgb --rate 1000 --duration 45
    run pgb-r5000 --mode pgb --rate 5000 --duration 30 --intake-procs 16
    run pgb-r20000 --mode pgb --rate 20000 --duration 20 --intake-procs 16 --drain-limit 120
    ;;
  broker)
    run redis-r5000 --mode redis --rate 5000 --duration 30 --intake-procs 16
    run kafka-r5000 --mode kafka --rate 5000 --duration 30 --intake-procs 16
    run redis-r20000 --mode redis --rate 20000 --duration 20 --intake-procs 16 --drain-limit 120
    run kafka-r20000 --mode kafka --rate 20000 --duration 20 --intake-procs 16 --drain-limit 120
    ;;
  broker2)
    run kafka-r1000 --mode kafka --rate 1000 --duration 30 --intake-procs 12
    run redis-r1000 --mode redis --rate 1000 --duration 30 --intake-procs 12
    run pg1-killworker --mode pg1 --rate 200 --duration 45 --kill worker --kill-at 15 --restart-after 8
    run kafka-killconsumer --mode kafka --rate 200 --duration 45 --kill consumer --kill-at 15 --restart-after 8
    ;;
  chaos)
    run pg1-spike --mode pg1 --scenario spike --rate 200 --duration 120
    run pg1-killworker --mode pg1 --rate 200 --duration 60 --kill worker --kill-at 20 --restart-after 8
    run kafka-killconsumer --mode kafka --rate 1000 --duration 45 --kill consumer --kill-at 15 --restart-after 8
    run redis-killconsumer --mode redis --rate 1000 --duration 45 --kill consumer --kill-at 15 --restart-after 8
    ;;
  diurnal)
    run pgb-diurnal --mode pgb --scenario diurnal --duration 600 --rate 235 --drain-limit 120
    ;;
esac
echo "== done $stage $(date +%T)"
