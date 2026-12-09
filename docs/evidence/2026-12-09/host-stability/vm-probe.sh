#!/bin/sh
# shellcheck disable=SC2012
echo "# journal boots"; journalctl --list-boots --no-pager 2>&1 | tail -5
echo "# persistent journal dir"; ls -la /var/log/journal 2>&1 | head -3
echo "# dmesg oom"; sudo dmesg -T 2>/dev/null | grep -iE "oom|out of memory|killed process|invoked oom" | tail -5; echo "rc=done"
echo "# kernel journal oom count"; sudo journalctl -k --no-pager 2>/dev/null | grep -icE "oom|out of memory"
echo "# df"; df -h / /var/lib/docker 2>&1
echo "# PSI"; cat /proc/pressure/memory /proc/pressure/cpu /proc/pressure/io
echo "# swappiness"; cat /proc/sys/vm/swappiness
echo "# meminfo"; grep -E "MemTotal|MemAvailable|SwapTotal|Cached|Slab|Dirty" /proc/meminfo
echo "# kernel"; uname -r
