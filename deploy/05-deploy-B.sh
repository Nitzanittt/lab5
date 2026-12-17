#!/usr/bin/env bash
# ============================================================================
# 实验五 · 在 B 上创建两个应用容器（只创建，不启动）
#
# 实验手册要求两个版本"依次运行"，因此本脚本只负责：
#   1. 从 A 内网拉取两个 jar（A 已构建完成）
#   2. 用完全相同的环境/JVM 参数创建 lab5-jpa、lab5-flux 两个容器
#   3. 创建后保持 stopped 状态；由 run_one.sh 在每次压测前启动且只启动一个
#
# 用法（在 B 上）：
#   export DB_PASSWORD='...'           # 必须显式提供，脚本没有默认口令
#   A=172.31.6.101 DBHOST=172.31.6.225 bash 05-deploy-B.sh
# 可选：DB_NAME DB_USER DB_PORT HEAP IMAGE OUT KEY
# ============================================================================
set -Eeuo pipefail
trap 'echo "[DEPLOY-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR

A="${A:-172.31.6.101}"
DBHOST="${DBHOST:-172.31.6.225}"
DB_PORT="${DB_PORT:-3306}"
DB_NAME="${DB_NAME:-oomall_demo}"
DB_USER="${DB_USER:-demouser}"
: "${DB_PASSWORD:?必须用环境变量 DB_PASSWORD 提供应用数据库口令（本脚本不含默认口令）}"
KEY="${KEY:-/root/.ssh/id_ed25519}"   # B→A 的私钥（A 的 authorized_keys 已含 B 公钥）
OUT="${OUT:-/root/lab5deploy}"
HEAP="${HEAP:-512m}"
IMAGE="${IMAGE:-eclipse-temurin:17-jre}"
JPA_PORT="${JPA_PORT:-8081}"
FLUX_PORT="${FLUX_PORT:-8082}"

mkdir -p "$OUT"
echo "=== 1. 从 A 拉取 jar（内网）==="
scp -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes \
    "root@$A:/root/dist/jpa.jar" "$OUT/jpa.jar"
scp -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes \
    "root@$A:/root/dist/webflux.jar" "$OUT/webflux.jar"
ls -l "$OUT"/jpa.jar "$OUT"/webflux.jar
sha256sum "$OUT"/jpa.jar "$OUT"/webflux.jar | tee "$OUT/jar.sha256"

echo "=== 2. 清理旧容器（含 join 模式；不强制删除运行中的容器）==="
# 安全约束：任何正在运行的应用容器都先中止部署，由人工明确停止后再重试；
# 只有处于 created/exited 状态的同名容器才允许删除并重建。
for c in lab5-jpa lab5-flux lab5-jpa-join; do
  st=$(docker ps -a --format '{{.Names}} {{.State}}' | awk -v n="$c" '$1==n{print $2}')
  if [ "$st" = "running" ]; then
    echo "!! $c 正在运行，05-deploy-B.sh 不会强制删除；请先明确停止后重试" >&2
    exit 1
  fi
  if [ -n "$st" ]; then
    echo "删除已停止的旧容器 $c（state=$st）"
    docker rm "$c" >/dev/null
  fi
done

COMMON_ENV=(
  -e TZ=Asia/Shanghai
  -e DB_HOST="$DBHOST" -e DB_PORT="$DB_PORT" -e DB_NAME="$DB_NAME"
  -e DB_USERNAME="$DB_USER" -e DB_PASSWORD="$DB_PASSWORD"
  -e SERVER_PORT=8080
)
JVM=(-Xms"$HEAP" -Xmx"$HEAP" -XX:+UseG1GC -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8)

echo "=== 3. 只创建、不启动 ==="
# docker create：容器处于 Created 状态，serve 端不监听端口、不占内存
docker create --name lab5-jpa --restart=no \
  "${COMMON_ENV[@]}" -e PRODUCTDEMOJPA_JPA=separate \
  -p "$JPA_PORT":8080 -v "$OUT/jpa.jar":/app.jar:ro \
  "$IMAGE" java "${JVM[@]}" -jar /app.jar >/dev/null

docker create --name lab5-flux --restart=no \
  "${COMMON_ENV[@]}" \
  -p "$FLUX_PORT":8080 -v "$OUT/webflux.jar":/app.jar:ro \
  "$IMAGE" java "${JVM[@]}" -jar /app.jar >/dev/null

echo "--- 容器状态（应全部为 Created / Exited，且没有处于 Up 的）---"
docker ps -a --format '{{.Names}}\t{{.Status}}\t{{.Image}}'
if [ -n "$(docker ps -q)" ]; then
  echo "!! 仍有容器在运行，请先停止：docker ps" >&2
  exit 1
fi

echo "=== 4. 参数一致性自检 ==="
for c in lab5-jpa lab5-flux; do
  echo "[$c] $(docker inspect "$c" --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -E 'DB_HOST|DB_NAME|DB_USERNAME|SERVER_PORT' | sort | tr '\n' ' ')"
  echo "[$c] cmd: $(docker inspect "$c" --format '{{join .Config.Cmd " "}}' | sed "s/$DB_PASSWORD/***/g")"
done
echo "完成：两个容器已创建但未启动；正式压测由 run_one.sh 逐个启动。"
