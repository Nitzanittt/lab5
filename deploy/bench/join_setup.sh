#!/usr/bin/env bash
# ============================================================================
# 实验五 · Join 补充实验容器（在 B 上：只创建、不启动）
#
# 目的：改用 join 映射（bean 名 "jpa"，单条关联查询）替代 separate 的 4 条分步查询，
#       单独观察"减少数据库往返"的收益。应用只存在 separate / jpa 两种 bean 模式，
#       PRODUCTDEMOJPA_JPA 写成 "join" 会在启动时失败（required a bean named 'join'）。
# Join 不参与主实验结论（主实验只比较 MVC+JPA 与 WebFlux+R2DBC）。
#
# 监控关系（最后一轮整改明确）：
#   * Join 容器名 lab5-jpa-join，与 lab5-jpa 共用 B 机宿主端口 8081，两者绝不同时运行；
#   * Prometheus 的 lab5-jpa job 采集 B:8081，Join 运行时自动接管该 target；
#   * run_one.sh 对 Join 仍传 job lab5-jpa；不需要、也不允许新增 lab5-jpa-join target。
#
# 用法（在 B 上）：
#   export DB_PASSWORD='...'          # 必填，无默认口令
#   A=172.31.6.101 DBHOST=172.31.6.225 bash join_setup.sh
#
# 安全流程（vFinal 3.2）：检查 Docker -> 检查 JAR（非空、可读、jar tf 可列）
#   -> 检查同名容器状态 -> 运行中立即中止（不强删）
#   -> 已停止时核对镜像/挂载/端口/Env 身份，确认是本实验 Join 容器后才删除重建
#   -> 用 docker create 创建（不启动），并复核状态为 created/exited。
# ============================================================================
set -Eeuo pipefail
trap 'echo "[JOINSETUP-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR

A="${A:-172.31.6.101}"
DBHOST="${DBHOST:-172.31.6.225}"
DB_PORT="${DB_PORT:-3306}"
DB_NAME="${DB_NAME:-oomall_demo}"
DB_USER="${DB_USER:-demouser}"
: "${DB_PASSWORD:?必须用环境变量 DB_PASSWORD 提供应用数据库口令（不设默认值）}"
KEY="${KEY:-/root/.ssh/id_ed25519}"
OUT="${OUT:-/root/lab5deploy}"
HEAP="${HEAP:-512m}"
IMAGE="${IMAGE:-eclipse-temurin:17-jre}"
NAME="lab5-jpa-join"
JPA_PORT="${JPA_PORT:-8081}"
JAR="${OUT}/jpa.jar"

echo "=== 1. 检查 B 机 Docker 可用 ==="
command -v docker >/dev/null 2>&1 || { echo "!! 本机没有 docker" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "!! Docker daemon 不可用" >&2; exit 1; }
echo "Docker 可用：$(docker version --format '{{.Server.Version}}')"

echo "=== 2. 检查 JAR（不修改 JAR 本身）==="
# 复用主实验已部署到 B 的 jar，避免再次跨机拷贝（四台未启用 sftp 子系统，
# 新版 OpenSSH 的 scp 默认走 sftp，会失败；只有 jar 缺失时才走 scp -O 回退）
if [ ! -s "$JAR" ]; then
  echo "$JAR 不存在或为空，尝试用 legacy scp 从 A 拷贝 ..."
  scp -O -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes \
      "root@$A:/root/dist/jpa.jar" "$JAR"
fi
[ -s "$JAR" ] || { echo "!! JAR 缺失或为空：$JAR" >&2; exit 1; }
[ -r "$JAR" ] || { echo "!! JAR 不可读：$JAR" >&2; exit 1; }
if command -v jar >/dev/null 2>&1; then
  jar tf "$JAR" >/dev/null || { echo "!! jar tf 无法列出内容，JAR 可能损坏" >&2; exit 1; }
  JAR_CHECK="jar tf OK"
elif command -v unzip >/dev/null 2>&1; then
  unzip -t "$JAR" >/dev/null || { echo "!! unzip -t 失败，JAR 可能损坏" >&2; exit 1; }
  JAR_CHECK="unzip -t OK"
else
  # 至少校验 ZIP magic，不修改文件
  MAGIC=$(head -c 2 "$JAR" | od -An -tx1 | tr -d ' \n')
  [ "$MAGIC" = "504b" ] || { echo "!! JAR 不是 ZIP/JAR 格式（magic=$MAGIC）" >&2; exit 1; }
  JAR_CHECK="ZIP magic OK（无 jar/unzip，仅做格式校验）"
fi
echo "JAR 校验：$JAR_CHECK，$(stat -c%s "$JAR") 字节，SHA-256 $(sha256sum "$JAR" | awk '{print $1}')"

echo "=== 3. 检查现存 $NAME 容器状态 ==="
STATE=$(docker ps -a --format '{{.Names}} {{.State}}' | awk -v n="$NAME" '$1==n{print $2}')
echo "同名容器状态=${STATE:-不存在}"
if [ "$STATE" = "running" ]; then
  echo "!! $NAME 正在运行：为避免中断正在进行的实验，本脚本不会强制删除运行中容器。" >&2
  echo "   请先明确停止该容器（docker stop $NAME）并确认后再重试。" >&2
  exit 1
fi

if [ -n "$STATE" ]; then
  echo "=== 4. 已停止容器身份核验（配置/挂载/端口/Env）==="
  CIMAGE=$(docker inspect "$NAME" --format '{{.Config.Image}}')
  MOUNTS=$(docker inspect "$NAME" --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} {{.Mode}}{{println}}{{end}}')
  PORTS=$(docker inspect "$NAME" --format '{{range $p, $b := .HostConfig.PortBindings}}{{$p}}={{(index $b 0).HostPort}}{{println}}{{end}}')
  ENVS=$(docker inspect "$NAME" --format '{{range .Config.Env}}{{println .}}{{end}}')
  printf '%s\n' "$MOUNTS" | sed 's/^/  mount: /'
  printf '%s\n' "$PORTS" | sed 's/^/  port : /'
  echo "  image: $CIMAGE"
  # 身份判定：镜像、只读挂载 jpa.jar:/app.jar、8081:8080、bean 模式、SERVER_PORT
  IDENTITY_OK=1
  [ "$CIMAGE" = "$IMAGE" ] || IDENTITY_OK=0
  echo "$MOUNTS" | grep -q "${JAR} -> /app.jar ro" || IDENTITY_OK=0
  echo "$PORTS" | grep -q "8080/tcp=${JPA_PORT}" || IDENTITY_OK=0
  echo "$ENVS" | grep -qx "PRODUCTDEMOJPA_JPA=jpa" || IDENTITY_OK=0
  echo "$ENVS" | grep -qx "SERVER_PORT=8080" || IDENTITY_OK=0
  if [ "$IDENTITY_OK" != "1" ]; then
    echo "!! 已停止的同名容器身份/挂载/端口/Env 与本实验 Join 配置不符，立即中止，不做删除。" >&2
    echo "   请人工核对：docker inspect $NAME" >&2
    exit 1
  fi
  echo "身份核验通过，按明确流程删除并重建（此容器处于 $STATE，未运行）"
  docker rm "$NAME" >/dev/null
else
  echo "=== 4. 无同名容器，直接创建 ==="
fi

echo "=== 5. 创建容器（只 create，不 start）==="
docker create --name "$NAME" --restart=no \
  -e TZ=Asia/Shanghai \
  -e DB_HOST="$DBHOST" -e DB_PORT="$DB_PORT" -e DB_NAME="$DB_NAME" \
  -e DB_USERNAME="$DB_USER" -e DB_PASSWORD="$DB_PASSWORD" \
  -e SERVER_PORT=8080 -e PRODUCTDEMOJPA_JPA=jpa \
  -p "${JPA_PORT}":8080 -v "${JAR}":/app.jar:ro \
  "$IMAGE" java -Xms"$HEAP" -Xmx"$HEAP" -XX:+UseG1GC \
  -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8 -jar /app.jar >/dev/null

NEW_STATE=$(docker ps -a --format '{{.Names}} {{.State}}' | awk -v n="$NAME" '$1==n{print $2}')
case "$NEW_STATE" in
  created|exited) echo "容器状态=$NEW_STATE（未启动，符合 setup 阶段要求）" ;;
  *) echo "!! 创建后状态异常：$NEW_STATE" >&2; exit 1 ;;
esac
echo "Join 容器已创建（未启动）；用 TARGET_CONTAINER=lab5-jpa-join 调 run_one.sh 压测。"
echo "监控：复用 Prometheus job lab5-jpa（B:${JPA_PORT}），不新增 lab5-jpa-join target。"
