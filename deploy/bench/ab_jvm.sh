#!/usr/bin/env bash
# ============================================================================
# 受控 A/B：查明"同一 jar 在两批次间吞吐差 ~2 倍"的原因
#
#   变量 1：运行时 JDK —— B 机上同一 jar 分别在 eclipse-temurin:17-jre / 21-jre 下各跑一档
#   变量 2：JVM 冷/热 —— 同一容器在"刚启动"与"已连续跑过一档"两种状态下各跑一档
#
# 固定：同并发、同 130/10/120 口径、同 30s 预热、同 JMX/CSV、同堆参数、严格单容器运行。
#
# 用法（在 A 上）：  bash ab_jvm.sh <threads> <run_id>
# ============================================================================
set -Eeuo pipefail
T="${1:-50}"; RID="${2:?run_id}"
B="${B:-172.31.9.91}"; BASE="${BASE:-/root/bench}"
KEY="${KEY:-/root/.ssh/id_b2b}"
JMETER="${JMETER:-/opt/apache-jmeter-5.6.3/bin/jmeter}"
JMETER_JAVA_HOME="${JMETER_JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
PROM="${PROM:-http://172.31.6.72:19090}"
TOTAL=130; RAMP=10; WARMUP=30
OUT="$BASE/results/$RID"; mkdir -p "$OUT"

ssh_b() { ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes root@"$B" "$@"; }

jm() { # $1=port $2=jtl $3=log $4=warmup_or_total $5=duration
  JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
  "$JMETER" -n -t "$BASE/ReadProduct.jmx" -Jthreads="$T" -Jramp="$RAMP" \
    -Jduration="$5" -Jhost="$B" -Jport="$1" -Jcsv="$BASE/product_pairs.csv" \
    -l "$2" -j "$3" >/dev/null 2>&1
}

tier() { # $1=label $2=container $3=port $4=restart(yes/no)
  local label="$1" c="$2" port="$3" restart="$4"
  echo "[$(date +%H:%M:%S)] >> $label ($c:$port restart=$restart)"
  ssh_b "docker stop lab5-jpa lab5-flux lab5-ab21 >/dev/null 2>&1 || true"
  if [ "$restart" = "yes" ]; then ssh_b "docker restart $c >/dev/null"; else ssh_b "docker start $c >/dev/null"; fi
  local ok=0
  for i in $(seq 1 60); do
    if curl -sf -o /dev/null --max-time 3 "http://$B:$port/actuator/health"; then ok=1; break; fi
    sleep 2
  done
  [ "$ok" = 1 ] || { echo "!! $label 健康检查失败"; return 13; }
  echo "[$(date +%H:%M:%S)]    health OK, warmup ${WARMUP}s"
  jm "$port" "$OUT/_w_${label}.jtl" "$OUT/_w_${label}.log" x "$WARMUP" || { echo "!! 预热失败"; return 14; }
  rm -f "$OUT/_w_${label}.jtl" "$OUT/_w_${label}.log"
  echo "[$(date +%H:%M:%S)]    measured ${TOTAL}s"
  # 线程级 CPU 采样：弄清 CPU 是被 http 工作线程、GC 线程还是连接池/其它线程吃掉
  ( ssh_b "P=\$(pgrep -f 'jar /app.jar' | head -1); for i in 1 2 3; do ps -L -p \$P -o tid,pcpu,comm --sort=-pcpu | head -14; echo '---'; sleep 25; done" \
      > "$OUT/${label}.threads.txt" 2>&1 ) &
  local sampler=$!
  jm "$port" "$OUT/${label}.jtl" "$OUT/${label}.log" x "$TOTAL" || { echo "!! 压测失败"; return 15; }
  wait "$sampler" 2>/dev/null || true
  python3 "$BASE/stat.py" "$OUT/${label}.jtl" "$OUT/${label}.log" "$RAMP" "$TOTAL" "$OUT/${label}.stat.json"
  local ws we
  ws=$(python3 -c "import json;print(json.load(open('$OUT/${label}.stat.json'))['window']['start_ms'])")
  we=$(python3 -c "import json;print(json.load(open('$OUT/${label}.stat.json'))['window']['end_ms'])")
  python3 "$BASE/mon.py" lab5-jpa "$ws" "$we" "$OUT/${label}.mon.json" "$PROM" || echo "(监控采集失败，继续)"
  python3 - "$OUT/${label}.stat.json" "$OUT/${label}.mon.json" "$label" <<'PY'
import json,sys
s=json.load(open(sys.argv[1])); m=json.load(open(sys.argv[2]))["metrics"] if len(sys.argv)>2 else {}
print("   %-10s thr=%7.2f avg=%6.2f p95=%4d p99=%4d  cores=%s heap=%.0f Bcpu=%.1f Ccpu=%.1f" % (
  sys.argv[3], s["throughput_rps"], s["avg_ms"], s["p95_ms"], s["p99_ms"],
  m.get("app_cpu_cores",{}).get("mean"), m.get("app_heap_mib",{}).get("mean") or 0,
  m.get("host_b_cpu_pct",{}).get("mean") or 0, m.get("host_c_cpu_pct",{}).get("mean") or 0))
PY
}

# ---- 0. 准备 21 镜像的等价容器（同一 jar、同一参数、仅 JDK 不同、端口 8083）----
: "${DB_PASSWORD:?需要 DB_PASSWORD 环境变量}"
ssh_b "docker rm -f lab5-ab21 >/dev/null 2>&1 || true
docker create --name lab5-ab21 --restart=no \
  -e TZ=Asia/Shanghai -e DB_HOST=172.31.6.225 -e DB_PORT=3306 -e DB_NAME=oomall_demo \
  -e DB_USERNAME=demouser -e DB_PASSWORD='$DB_PASSWORD' -e SERVER_PORT=8080 \
  -e PRODUCTDEMOJPA_JPA=separate -p 8083:8080 -v /root/lab5deploy/jpa.jar:/app.jar:ro \
  eclipse-temurin:21-jre java -Xms512m -Xmx512m -XX:+UseG1GC \
  -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8 -jar /app.jar >/dev/null
docker image inspect eclipse-temurin:21-jre --format 'ab21 镜像={{.Config.Labels}}' >/dev/null && echo 'ab21 容器已创建（JDK 21，端口 8083）'"

echo "===== A/B 开始：并发 $T ====="
tier "jdk17_cold" lab5-jpa    8081 yes
tier "jdk17_warm" lab5-jpa    8081 no
tier "jdk21_cold" lab5-ab21   8083 yes
echo "===== 汇总 ====="
python3 - "$OUT" <<'PY'
import glob,json,os,sys
for f in sorted(glob.glob(os.path.join(sys.argv[1],"*.stat.json"))):
    d=json.load(open(f))
    print("%-14s thr=%7.2f avg=%6.2f p99=%4d" % (os.path.basename(f).replace(".stat.json",""), d["throughput_rps"], d["avg_ms"], d["p99_ms"]))
PY
echo "===== A/B 结束 ====="
