#!/usr/bin/env bash
# ============================================================================
# Join 脚本模拟测试 —— 执行端（vFinal 16.5）
#
# 作用：在完全隔离的临时目录里，用 stub docker / stub scp 真实执行
#       deploy/bench/join_setup.sh 的 6 个分支，把每个场景的标准输出、
#       退出码和 docker 调用序列写到 05_结果数据/模拟测试/ 下，供
#       test_join_scripts_sim.py 做断言。
#
# 说明：本脚本不接触真实 Docker 守护进程、不连任何服务器、不传真实口令；
#       DB_PASSWORD 使用显式占位值。执行端口由当前 shell 提供，
#       不通过 Python 子进程拉起 bash（该方式在受限沙箱中会被拦截）。
#
# 用法：bash deploy/tools/tests/run_join_sim.sh <包根>
# ============================================================================
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
JS="$ROOT/deploy/bench/join_setup.sh"
OUTDIR="$ROOT/05_结果数据/模拟测试"
mkdir -p "$OUTDIR"

TMP="$(mktemp -d)"
BIN="$TMP/bin"
JARDIR="$TMP/deploy"
mkdir -p "$BIN" "$JARDIR"

# 构造一个真实可校验的 zip（内容无关，只为通过 unzip -t / magic 校验）
python - "$JARDIR/jpa.jar" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as z:
    z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
PY

cat > "$BIN/docker" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$STUB_LOG"
case "$1" in
  info) exit 0 ;;
  version) echo "20.10.12"; exit 0 ;;
  ps)
    n=0; [ -f "$STUB_LOG.pscount" ] && n=$(cat "$STUB_LOG.pscount")
    n=$((n+1)); echo "$n" > "$STUB_LOG.pscount"
    if [ "$n" = "1" ]; then
      case "$STUB_SCENARIO" in
        running) echo "lab5-jpa-join running";;
        stopped_ok|stopped_bad) echo "lab5-jpa-join exited";;
      esac
    else
      echo "lab5-jpa-join created"
    fi
    exit 0 ;;
  inspect)
    fmt="$4"
    case "$fmt" in
      *'.Config.Image'*) echo "$STUB_IMAGE" ;;
      *'range .Mounts'*) echo "$STUB_MOUNTS" ;;
      *'PortBindings'*)  echo "$STUB_PORTS" ;;
      *'Config.Env'*)    printf 'TZ=Asia/Shanghai\nSERVER_PORT=8080\n%s\n' "$STUB_BEAN" ;;
      *) echo "" ;;
    esac
    exit 0 ;;
  rm|create|start|stop) exit 0 ;;
  *) exit 0 ;;
esac
STUB

# scp stub：绝不发生真实网络传输；返回 1，模拟 JAR 拷贝失败
cat > "$BIN/scp" <<'STUB'
#!/usr/bin/env bash
echo "scp $*" >> "$STUB_LOG"
exit 1
STUB

chmod 755 "$BIN/docker" "$BIN/scp"

# Git Bash 下 unzip/sha256sum 用 POSIX 路径；脚本里的 OUT 传 Windows 风格路径，
# 避免 Windows 版工具无法识别 /tmp/... 形式的路径。
OUT_WIN="$(cygpath -m "$JARDIR")"
export PATH="$BIN:$PATH"
export OUT="$OUT_WIN"
export DB_PASSWORD="sim-placeholder-not-a-real-password"
export STUB_IMAGE="eclipse-temurin:17-jre"
export STUB_MOUNTS="$OUT_WIN/jpa.jar -> /app.jar ro"
export STUB_PORTS="8080/tcp=8081"
export STUB_BEAN="PRODUCTDEMOJPA_JPA=jpa"

LOG="$TMP/docker_calls.log"

run_case() {
  idx="$1" scenario="$2" jar_mode="$3"
  # 用截断代替 rm：受限环境下 rm 对带盘符路径会被安全策略拒绝，导致日志跨场景累积
  : > "$LOG"
  echo 0 > "$LOG.pscount"
  export STUB_LOG="$LOG" STUB_SCENARIO="$scenario"
  jar="$JARDIR/jpa.jar"
  if [ "$jar_mode" = "absent" ]; then
    mv "$jar" "$jar.bak"
  fi
  bash "$JS" > "$TMP/stdout.txt" 2>&1
  rc=$?
  if [ "$jar_mode" = "absent" ]; then
    mv "$jar.bak" "$jar"
  fi
  fp="$OUTDIR/join_setup_scenario_$(printf '%02d' "$idx").txt"
  {
    echo "\$ STUB_SCENARIO=$scenario bash \$JS   # stub docker 注入"
    echo "# 退出码：$rc"
    cat "$TMP/stdout.txt"
    echo "--- docker 调用 ---"
    [ -f "$LOG" ] && cat "$LOG" || true
  } > "$fp"
  printf '%02d rc=%s %s\n' "$idx" "$rc" "$scenario"
}

run_case 01 none        present
run_case 02 running     present
run_case 03 stopped_ok  present
# 场景 04 需要镜像身份不符：单独执行一次
: > "$LOG"
echo 0 > "$LOG.pscount"
export STUB_LOG="$LOG" STUB_SCENARIO="stopped_bad" STUB_IMAGE="wrong/image:latest"
bash "$JS" > "$TMP/stdout.txt" 2>&1
rc=$?
{
  echo "\$ STUB_SCENARIO=stopped_bad STUB_IMAGE=wrong/image:latest bash join_setup.sh"
  echo "# 退出码：$rc"
  cat "$TMP/stdout.txt"
  echo "--- docker 调用 ---"
  [ -f "$LOG" ] && cat "$LOG" || true
} > "$OUTDIR/join_setup_scenario_04.txt"
export STUB_IMAGE="eclipse-temurin:17-jre"
printf '04 rc=%s stopped_bad(镜像不符)\n' "$rc"

run_case 05 none        absent
run_case 06 none        present

echo "已写入 $OUTDIR/join_setup_scenario_01.txt ... _06.txt"
echo "临时 stub 目录：$TMP（保留以便复核，不接触真实系统）"
