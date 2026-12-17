#!/usr/bin/env bash
# 用容器 cgroup 的 cpu.stat 直接量「每请求 CPU 时间」，同时和 Micrometer 的 process_cpu_usage 对照，
# 目的是确认 process_cpu_usage 的真实量纲（占整机容量比例 / 核数），以及并发下每请求 CPU 是否真的翻倍。
set -Eeuo pipefail
B="${B:-172.31.9.91}"; BASE="${BASE:-/root/bench}"; KEY="${KEY:-/root/.ssh/id_b2b}"
JMETER="${JMETER:-/opt/apache-jmeter-5.6.3/bin/jmeter}"
JMETER_JAVA_HOME="${JMETER_JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
OUT="$BASE/results/cgcheck"; mkdir -p "$OUT"
ssh_b() { ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes root@"$B" "$@"; }

usage_usec() {
  local cg
  cg=$(ssh_b "id=\$(docker inspect lab5-jpa --format '{{.Id}}'); cat /sys/fs/cgroup/system.slice/docker-\$id.scope/cpu.stat | awk '/usage_usec/{print \$2}'")
  echo "$cg"
}

probe() { # $1=threads $2=duration
  local t="$1" d="$2"
  ssh_b "docker stop lab5-flux lab5-jpa lab5-ab21 lab5-abold >/dev/null 2>&1 || true; docker start lab5-jpa >/dev/null"
  for i in $(seq 1 40); do curl -sf -o /dev/null --max-time 3 "http://$B:8081/actuator/health" && break; sleep 2; done
  JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
    "$JMETER" -n -t "$BASE/ReadProduct.jmx" -Jthreads="$t" -Jramp=5 -Jduration=20 \
    -Jhost="$B" -Jport=8081 -Jcsv="$BASE/product_pairs.csv" \
    -l "$OUT/w_$t.jtl" -j "$OUT/w_$t.log" >/dev/null 2>&1
  local u1 u2
  u1=$(usage_usec)
  JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
    "$JMETER" -n -t "$BASE/ReadProduct.jmx" -Jthreads="$t" -Jramp=5 -Jduration="$d" \
    -Jhost="$B" -Jport=8081 -Jcsv="$BASE/product_pairs.csv" \
    -l "$OUT/m_$t.jtl" -j "$OUT/m_$t.log" >/dev/null 2>&1
  u2=$(usage_usec)
  # Micrometer 在同一时刻的读数
  local mu
  mu=$(curl -s "http://$B:8081/actuator/prometheus" | awk '/^process_cpu_usage /{print $2}')
  local n
  n=$(python3 - "$OUT/m_$t.jtl" <<'PY'
import csv,sys
n=0
with open(sys.argv[1],encoding='utf-8',errors='replace') as f:
    r=csv.reader(f); next(r)
    for _ in r: n+=1
print(n)
PY
)
  python3 - "$t" "$d" "$n" "$u1" "$u2" "$mu" <<'PY'
import sys
t=int(sys.argv[1]); d=float(sys.argv[2]); n=int(sys.argv[3])
u1=int(sys.argv[4]); u2=int(sys.argv[5]); mu=sys.argv[6]
cpu_s=(u2-u1)/1e6
print("threads=%-4d samples=%-7d cgroup_cpu=%.2fs  cpu_per_req=%.3f ms  rps=%.1f  micrometer_process_cpu_usage=%s (×2=%.2f)"
      % (t, n, cpu_s, 1000*cpu_s/max(n,1), n/d, mu, 2*float(mu) if mu else 0))
PY
}

echo "=== cgroup 口径核查 ==="
probe 1 40
probe 50 40
probe 50 40
ssh_b "docker stop lab5-jpa >/dev/null 2>&1 || true"
echo "=== 结束 ==="
