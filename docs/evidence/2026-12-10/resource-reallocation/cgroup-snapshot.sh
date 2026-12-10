#!/usr/bin/env bash
# 컨테이너별 cgroup v2 memory.peak/current/max/events + cpu.stat 스냅샷(TSV). 사용: cgroup-snapshot.sh > out.tsv
# memory.peak = 컨테이너 생성 이후 cgroup 메모리(page cache 포함) 최대. working set(cAdvisor)보다 크거나 같음
map=$(docker ps --no-trunc --filter name=aiops- --format '{{.ID}} {{.Names}}')
printf 'name\tpeak_mib\tcurrent_mib\tmax_mib\toom_kill\tmem_max_events\tcpu_usage_s\tthrottled_periods\tnr_periods\n'
# shellcheck disable=SC2016
echo "$map" | colima ssh -- bash -c '
while read id name; do
  d=/sys/fs/cgroup/docker/$id
  [ -d "$d" ] || continue
  peak=$(cat $d/memory.peak); cur=$(cat $d/memory.current); max=$(cat $d/memory.max)
  oom=$(awk "/^oom_kill /{print \$2}" $d/memory.events); mx=$(awk "/^max /{print \$2}" $d/memory.events)
  cpu=$(awk "/^usage_usec/{printf \"%.2f\", \$2/1e6}" $d/cpu.stat)
  thr=$(awk "/^nr_throttled/{print \$2}" $d/cpu.stat); per=$(awk "/^nr_periods/{print \$2}" $d/cpu.stat)
  [ "$max" = max ] || max=$((max/1048576))
  awk -v n="$name" -v p="$peak" -v c="$cur" -v m="$max" -v o="$oom" -v x="$mx" -v u="$cpu" -v t="$thr" -v r="$per" "BEGIN{printf \"%s\\t%.1f\\t%.1f\\t%s\\t%s\\t%s\\t%s\\t%s\\t%s\\n\", n, p/1048576, c/1048576, m, o, x, u, t, r}"
done'
