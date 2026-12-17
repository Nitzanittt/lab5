#!/usr/bin/env bash
# ============================================================================
# 实验五 · 单档压测（严格依次运行，失败即中止）
#
#   run_one.sh <jpa|flux> <threads> <run_id> [total_s] [ramp_s] [warmup_s]
#
# 固定正式口径（vFinal 第 3.5 / 4.1 节）：total=130s，ramp=10s，steady=120s，warmup=45s
# 时间基准：JMeter 日志 "Running test (epoch_ms)"；统计窗口 [start+ramp, start+total)
# 冒烟测试：必须 ALLOW_NONSTANDARD=1 且 run_id 以 smoke_ 开头，meta/stat 写 nonstandard=true；
#           结果只用于验证脚本与接口，不进入正式汇总、报告主表、正式 JTL 归档或正式复算。
#
# 关键协议：同一版本的 5 个档位共用同一个 JVM 实例（容器只在版本切换时启动一次）；
# "依次运行"指两个版本/Join 不同时运行，不要求同一版本每档重启。
#
# 强制规则（最后一轮整改）：
#   1. 先在 B 机确认目标容器存在、状态合法、端口映射与版本匹配，才允许停止其它容器
#   2. 记录实际停止了哪些容器；停止后、启动后各检查一次运行中的实验应用
#   3. 健康检查 → 预热 → 正式压测，逐级门禁，任一步失败立即退出（sweep 由 driver 中止）
#   4. JMeter 非 0 / JTL 缺失或空 / stat 失败 / 必需监控缺失 → 该档失败
#   5. 预热样本不进入正式 JTL，但保留预热完成证据（日志 SHA-256、退出码、起止时间）
#
# 在 A 上运行。B、C 通过内网访问。
# ============================================================================
set -Eeuo pipefail
trap 'echo "[TIER-FAIL] $V/$T: line $LINENO: $BASH_COMMAND" >&2' ERR

V="${1:?jpa|flux}"; T="${2:?threads}"; RID="${3:?run_id}"
TOTAL="${4:-130}"; RAMP="${5:-10}"; WARMUP="${6:-45}"
STEADY=$((TOTAL - RAMP))
ALLOW_NONSTANDARD="${ALLOW_NONSTANDARD:-0}"

[ "$V" = "jpa" ] || [ "$V" = "flux" ] || { echo "版本必须是 jpa 或 flux"; exit 2; }

# ---------- 1. 正式协议 / 冒烟非标准标记（vFinal 3.5、4.1）----------
NONSTANDARD=0
if [ "$TOTAL" != "130" ] || [ "$RAMP" != "10" ] || [ "$STEADY" != "120" ]; then
  if [ "$ALLOW_NONSTANDARD" != "1" ]; then
    echo "!! 正式运行必须 total=130 ramp=10 steady=120；实测 ${TOTAL}/${RAMP}/${STEADY}。" >&2
    echo "   若确为冒烟测试，须显式 ALLOW_NONSTANDARD=1 且 run_id 以 smoke_ 开头。" >&2
    exit 20
  fi
  case "$RID" in
    smoke_*) NONSTANDARD=1 ;;
    *) echo "!! 非标准参数只能用于冒烟（run_id 必须以 smoke_ 开头），当前 run_id=$RID" >&2; exit 20 ;;
  esac
fi
if [ "$ALLOW_NONSTANDARD" = "1" ] && [ "$NONSTANDARD" = "0" ]; then
  echo "!! ALLOW_NONSTANDARD=1 只允许与冒烟 run_id 及非标准时长同时使用" >&2
  exit 20
fi
PROTOCOL_STANDARD=$([ "$NONSTANDARD" = "0" ] && echo true || echo false)

# ---------- 2. 目标容器 / Prometheus job（vFinal 3.1、3.6）----------
PORT=$([ "$V" = "jpa" ] && echo 8081 || echo 8082)
TARGET="${TARGET_CONTAINER:-lab5-$V}"
case "$TARGET" in
  lab5-jpa)       MODE=separate; PROM_JOB=lab5-jpa;  EXPECT_PORT=8081 ;;
  lab5-jpa-join)  MODE=join;     PROM_JOB=lab5-jpa;  EXPECT_PORT=8081 ;;
  lab5-flux)      MODE=r2dbc;    PROM_JOB=lab5-flux; EXPECT_PORT=8082 ;;
  *) echo "!! 未知目标容器 $TARGET" >&2; exit 2 ;;
esac
[ "$PORT" = "$EXPECT_PORT" ] || { echo "!! 版本 $V 与容器 $TARGET 端口不一致" >&2; exit 2; }
if [ "$TARGET" = "lab5-jpa-join" ] && [ "$V" != "jpa" ]; then
  echo "!! Join 补充实验必须调用 run_one.sh jpa" >&2; exit 2
fi
# Join 复用 lab5-jpa job，不新增 lab5-jpa-join target
OTHERS=$(echo "lab5-jpa lab5-flux lab5-jpa-join lab5-ab21 lab5-abold" | tr ' ' '\n' | grep -v "^$TARGET$" | tr '\n' ' ')

B="${B:-172.31.9.91}"
BASE="${BASE:-/root/bench}"
OUT="$BASE/results/$RID"
KEY="${KEY:-/root/.ssh/id_b2b}"
JMETER="${JMETER:-/opt/apache-jmeter-5.6.3/bin/jmeter}"
JMETER_JAVA_HOME="${JMETER_JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
PROM="${PROM:-http://172.31.6.72:19090}"

mkdir -p "$OUT"
JTL="$OUT/${V}_${T}.jtl"
JLOG="$OUT/${V}_${T}_jmeter.log"
META="$OUT/${V}_${T}.meta.json"
WARM_JTL="$OUT/_warm_${V}_${T}.jtl"
WARM_LOG="$OUT/_warm_${V}_${T}.log"

ssh_b() { ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes root@"$B" "$@"; }

echo "[$(date +%H:%M:%S)] === $V threads=$T run=$RID total=${TOTAL}s ramp=${RAMP}s steady=${STEADY}s warmup=${WARMUP}s mode=${MODE} target=${TARGET} job=${PROM_JOB} nonstandard=${NONSTANDARD} ==="
if [ "$NONSTANDARD" = "1" ]; then
  echo "[SMOKE] 非标准冒烟：结果只用于脚本/接口验证，禁止进入正式汇总、报告主表、正式 JTL 归档或正式复算"
fi

# ---------- 3. 先检查目标，再停止其他容器（vFinal 3.4）----------
echo "[$(date +%H:%M:%S)] 目标容器预检查（此时未停止任何容器）"
TARGET_INFO=$(ssh_b "docker inspect $TARGET --format '{{.State.Status}}|{{.Config.Image}}' 2>/dev/null" || true)
[ -n "$TARGET_INFO" ] || { echo "!! 目标容器 $TARGET 不存在；未停止任何其它容器" >&2; exit 10; }
T_STATE="${TARGET_INFO%%|*}"
T_IMAGE="${TARGET_INFO##*|}"
case "$T_STATE" in
  running|created|exited|paused) ;;
  *) echo "!! 目标容器状态不合法：$T_STATE" >&2; exit 10 ;;
esac
T_PORTS=$(ssh_b "docker port $TARGET 8080/tcp 2>/dev/null | head -1" || true)
echo "$T_PORTS" | grep -qE ":${EXPECT_PORT}$" \
  || { echo "!! 目标容器端口映射不符（期望 8080/tcp → :${EXPECT_PORT}，实际 ${T_PORTS:-无}）" >&2; exit 10; }
echo "目标容器 OK：state=$T_STATE image=$T_IMAGE port=${T_PORTS}"

echo "[$(date +%H:%M:%S)] 其它实验容器状态检查"
OTHER_STATES=$(ssh_b "docker ps -a --format '{{.Names}} {{.State}}' | grep -E '^lab5-(jpa|flux|jpa-join|ab21|abold) ' || true")
printf '%s\n' "$OTHER_STATES" | sed 's/^/  /'
# 允许不存在的容器停止操作做受控处理，但必须记录实际停止了哪些容器
STOPPED=""
for c in $OTHERS; do
  st=$(printf '%s\n' "$OTHER_STATES" | awk -v n="$c" '$1==n{print $2}')
  if [ "$st" = "running" ]; then
    ssh_b "docker stop $c >/dev/null" || { echo "!! 停止 $c 失败" >&2; exit 11; }
    STOPPED="$STOPPED $c"
  fi
done
echo "实际停止的容器：${STOPPED:-无（其余容器本来未运行或不存在）}"
RUNNING=$(ssh_b "docker ps --format '{{.Names}}'" | tr '\n' ' ' | sed 's/ *$//')
case "$RUNNING" in
  ""|"$TARGET") ;;
  *) echo "!! 停止后仍有其它容器运行：$RUNNING" >&2; exit 11 ;;
esac

# ---------- 4. 启动目标容器或复用已经运行的目标容器 ----------
if [ "$RUNNING" != "$TARGET" ]; then
  ssh_b "docker start $TARGET >/dev/null"
  STARTED_NOW=1
else
  STARTED_NOW=0
fi
RUNNING=$(ssh_b "docker ps --format '{{.Names}}'" | tr '\n' ' ' | sed 's/ *$//')
echo "运行中：$RUNNING（本档$( [ "$STARTED_NOW" = 1 ] && echo '新启动容器' || echo '复用已运行容器' )）"
if [ "$RUNNING" != "$TARGET" ]; then
  echo "!! 启动后运行中的实验应用应只有 $TARGET，实际：$RUNNING" >&2; exit 12
fi

# ---------- 5. 健康检查 ----------
HEALTH_OK=0
for i in $(seq 1 60); do
  if curl -sf -o /dev/null --max-time 3 "http://$B:$PORT/actuator/health"; then HEALTH_OK=1; break; fi
  sleep 2
done
[ "$HEALTH_OK" = "1" ] || { echo "!! 健康检查未通过（60 次）" >&2; exit 13; }
echo "[$(date +%H:%M:%S)] health OK"

# ---------- 6. 定长预热（保留完成证据，vFinal 3.7）----------
echo "[$(date +%H:%M:%S)] warmup ${WARMUP}s ..."
WARM_START_MS=$(date +%s%3N); WARM_START_ISO=$(date -Iseconds)
set +e
JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
"$JMETER" -n -t "$BASE/ReadProduct.jmx" \
  -Jthreads="$T" -Jramp="$RAMP" -Jduration="$WARMUP" \
  -Jhost="$B" -Jport="$PORT" -Jcsv="$BASE/product_pairs.csv" \
  -l "$WARM_JTL" -j "$WARM_LOG" >/dev/null 2>&1
WARM_RC=$?
set -e
WARM_END_MS=$(date +%s%3N); WARM_END_ISO=$(date -Iseconds)
[ "$WARM_RC" -eq 0 ] || { echo "!! 预热 JMeter 退出码 $WARM_RC（日志 $WARM_LOG 保留）" >&2; exit 14; }
WARM_JTL_OK=$([ -s "$WARM_JTL" ] && echo true || echo false)
WARM_LOG_SHA=$(sha256sum "$WARM_LOG" | awk '{print $1}')
# 只删除预热样本 JTL（不得混入正式 JTL），预热日志哈希与退出码写入 meta 证据
rm -f "$WARM_JTL"
echo "预热完成：${WARMUP}s，退出码 0，日志 SHA-256 ${WARM_LOG_SHA}；预热样本 JTL 已删除，日志哈希保留"

# ---------- 7. 正式压测 ----------
echo "[$(date +%H:%M:%S)] measured ${TOTAL}s ..."
set +e
JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
"$JMETER" -n -t "$BASE/ReadProduct.jmx" \
  -Jthreads="$T" -Jramp="$RAMP" -Jduration="$TOTAL" \
  -Jhost="$B" -Jport="$PORT" -Jcsv="$BASE/product_pairs.csv" \
  -l "$JTL" -j "$JLOG" >/dev/null 2>&1
JM_RC=$?
set -e
[ "$JM_RC" -eq 0 ] || { echo "!! JMeter 退出码 $JM_RC" >&2; exit 15; }
[ -s "$JTL" ] || { echo "!! JTL 缺失或为空：$JTL" >&2; exit 16; }

# ---------- 8. 统计（严格 130/10/120 或显式冒烟标记）----------
ALLOW_NONSTANDARD="$ALLOW_NONSTANDARD" RUN_ID="$RID" \
python3 "$BASE/stat.py" "$JTL" "$JLOG" "$RAMP" "$TOTAL" "$OUT/${V}_${T}.stat.json" \
  || { echo "!! stat.py 失败" >&2; exit 17; }

WS=$(python3 -c "import json;print(json.load(open('$OUT/${V}_${T}.stat.json'))['window']['start_ms'])")
WE=$(python3 -c "import json;print(json.load(open('$OUT/${V}_${T}.stat.json'))['window']['end_ms'])")

# ---------- 9. 同窗口监控（Join 复用 lab5-jpa，必需指标缺失即失败）----------
python3 "$BASE/mon.py" "$PROM_JOB" "$WS" "$WE" "$OUT/${V}_${T}.mon.json" "$PROM" \
  || { echo "!! 监控采集失败或缺失必需指标" >&2; exit 18; }

# ---------- 10. 记录证据（vFinal 3.6、3.7）----------
JMX_SHA=$(sha256sum "$BASE/ReadProduct.jmx" | awk '{print $1}')
CSV_SHA=$(sha256sum "$BASE/product_pairs.csv" | awk '{print $1}')
JTL_SHA=$(sha256sum "$JTL" | awk '{print $1}')
LOG_SHA=$(sha256sum "$JLOG" | awk '{print $1}')
JAVA_VER=$(grep -m1 "java.version" "$JLOG" | sed 's/.*java.version=//' || true)
cat > "$META" <<JSON
{
  "run_id": "$RID",
  "version": "$V",
  "threads": $T,
  "mode": "$MODE",
  "target_container": "$TARGET",
  "prometheus_job": "$PROM_JOB",
  "nonstandard": $([ "$NONSTANDARD" = "1" ] && echo true || echo false),
  "protocol_standard": $PROTOCOL_STANDARD,
  "total_duration_s": $TOTAL,
  "ramp_up_s": $RAMP,
  "steady_duration_s": $STEADY,
  "warmup_s": $WARMUP,
  "container_started_for_this_tier": $STARTED_NOW,
  "stopped_containers": "$(echo "$STOPPED" | sed 's/^ *//')",
  "jmeter": "$JMETER",
  "jmeter_java_version": "$JAVA_VER",
  "jmx_sha256": "$JMX_SHA",
  "csv_sha256": "$CSV_SHA",
  "jtl_sha256": "$JTL_SHA",
  "jmeter_log_sha256": "$LOG_SHA",
  "jmeter_exit_code": $JM_RC,
  "only_target_running": "$RUNNING",
  "window_start_ms": $WS,
  "window_end_ms": $WE,
  "warmup": {
    "start": "$WARM_START_ISO",
    "end": "$WARM_END_ISO",
    "duration_s": $WARMUP,
    "started_ms": $WARM_START_MS,
    "ended_ms": $WARM_END_MS,
    "jmeter_exit_code": $WARM_RC,
    "jmeter_log_sha256": "$WARM_LOG_SHA",
    "warmup_jtl_generated": $WARM_JTL_OK,
    "note": "预热样本 JTL 已删除（不进入正式统计窗口），预热 JMeter 日志哈希与退出码保留为完成证据"
  },
  "finished_at": "$(date -Iseconds)"
}
JSON

echo "[$(date +%H:%M:%S)] done $V/$T → $JTL"
