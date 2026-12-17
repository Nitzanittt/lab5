#!/usr/bin/env bash
# ============================================================================
# 实验五 · C 机（数据库）环境脚本（从零可复现，vFinal 最后一轮整改版）
#
# 高风险脚本：先识别真实数据卷、先备份并验证、再停止和替换容器。
#   - Docker + MySQL 8.0.46（固定 tag）
#   - 用 docker inspect 读旧容器 Mounts，确认 /var/lib/mysql 实际挂载源
#   - 决策矩阵（vFinal 8.1）：任何数据位置无法确定、身份不符、凭据错误立即中止
#   - 备份流输出到 C 机宿主机持久目录，gzip -t + SHA-256 + 体积检查通过后才能替换
#   - 临时 option file 在 EXIT trap 中清理（成功/失败都清理，且清理失败不掩盖原始失败原因）
#   - 首次初始化的 root 口令用 600 权限临时 env file 传入，不进 docker run 命令行参数；
#     注意 Docker 管理员仍可 docker inspect 读到容器环境变量，不声称对 Docker 管理员隐藏密码
#   - mysqld_exporter 0.15.1 通过 --config.my-cnf 提供账号口令，不依赖自定义环境变量
#   - exporter 为强制依赖，实测 /metrics 返回 mysql_up 1 才算成功
#
# 用法（在 C 上）：
#   export MYSQL_ROOT_PASS='...' DB_PASSWORD='...' MYSQLD_EXPORTER_PASSWORD='...'
#   bash 03-setup-C.sh
# 可选：DB_NAME DB_USER MYSQLD_EXPORTER_USER DOCKER MYSQL_IMAGE MYSQL_DATA_DIR
#       SQL_FILE DUMP BACKUP_DIR
# ============================================================================
set -Eeuo pipefail
trap 'echo "[C-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR
log() { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
export DEBIAN_FRONTEND=noninteractive

OPT=/opt
DB_NAME="${DB_NAME:-oomall_demo}"
DB_USER="${DB_USER:-demouser}"
: "${DB_PASSWORD:?必须用环境变量 DB_PASSWORD 提供应用数据库口令（不设默认值）}"
: "${MYSQL_ROOT_PASS:?必须用环境变量 MYSQL_ROOT_PASS 提供 root 口令（不设默认值）}"
: "${MYSQLD_EXPORTER_USER:?必须用环境变量 MYSQLD_EXPORTER_USER 提供监控账号名}"
: "${MYSQLD_EXPORTER_PASSWORD:?必须用环境变量 MYSQLD_EXPORTER_PASSWORD 提供监控账号口令}"
DOCKER="${DOCKER:-lab5-mysql}"
MYSQL_IMAGE="${MYSQL_IMAGE:-mysql:8.0.46}"
# 实测 C 机 bind mount 为 /opt/lab5/mysql；从零部署时也用同一路径，避免建出空库
MYSQL_DATA_DIR="${MYSQL_DATA_DIR:-/opt/lab5/mysql}"
SQL_FILE="${SQL_FILE:-/root/product.sql}"
DUMP="${DUMP:-/root/oomall_demo.sql.gz}"
BACKUP_DIR="${BACKUP_DIR:-/root/lab5-backups}"
BACKUP_EVID=/root/lab5-db-backup-pre-rebuild.json
INSPECT_EVID=/root/lab5-db-pre-rebuild-inspect.json
NODE_EXPORTER_VER="1.8.2"
MYSQLD_EXPORTER_VER="0.15.1"

PRE_CNF=/root/.lab5-pre-my.cnf
ENV_FILE=/root/.lab5-mysql-init.env
EXPORTER_CNF=/etc/mysqld_exporter.cnf

# SQL 字符串字面量可靠转义（vFinal 8.5）：口令含单引号/反斜杠不破坏 SQL 语法。
# MySQL 默认开启反斜杠转义（未启用 NO_BACKSLASH_ESCAPES），故 \ -> \\，' -> \'。
sql_quote() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e "s/'/\\\\'/g"
}
DB_PASS_SQL=$(sql_quote "$DB_PASSWORD")
ROOT_PASS_SQL=$(sql_quote "$MYSQL_ROOT_PASS")
EXP_PASS_SQL=$(sql_quote "$MYSQLD_EXPORTER_PASSWORD")

# EXIT 清理：只清理临时凭据文件，绝不清理数据目录、备份文件或数据库容器。
cleanup_creds() {
  local rc=$?
  if docker ps -a --format '{{.Names}}' | grep -qx "$DOCKER"; then
    docker exec "$DOCKER" sh -c "rm -f $PRE_CNF /root/.lab5-import-my.cnf" >/dev/null 2>&1 || true
  fi
  rm -f "$ENV_FILE" >/dev/null 2>&1 || true
  echo "[C-CLEANUP] 临时 option file / init env file 已清理（退出码 $rc 保持原样）"
  return $rc
}
trap cleanup_creds EXIT

log "0. 基础信息"
. /etc/os-release; echo "OS=$PRETTY_NAME CPU=$(nproc) MEM=$(free -m|awk '/Mem:/{print $2}')MB"

log "1. Docker（Ubuntu 仓库 docker.io；不覆盖已有 /etc/docker/daemon.json）"
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -qq
  apt-get install -y -qq docker.io >/dev/null
fi
systemctl enable --now docker >/dev/null 2>&1 || true
echo "实测 Docker server = $(docker version --format '{{.Server.Version}}')（来自 Ubuntu docker.io 仓库，不写死版本）"

# ---------------------------------------------------------------- 真实数据卷识别
log "2. 识别旧容器与真实数据卷（docker inspect Mounts，vFinal 8.1）"
OLD_STATE=$(docker ps -a --format '{{.Names}} {{.State}}' | awk -v n="$DOCKER" '$1==n{print $2}')
INITIALIZED=0
[ -d "$MYSQL_DATA_DIR" ] && [ -n "$(ls -A "$MYSQL_DATA_DIR" 2>/dev/null)" ] && INITIALIZED=1
NORM_DIR=$(readlink -f "$MYSQL_DATA_DIR" 2>/dev/null || echo "$MYSQL_DATA_DIR")

MOUNT_TYPE="none"; MOUNT_SRC="none"; MOUNT_DST="none"; INSPECT_JSON="{}"
if [ -n "$OLD_STATE" ]; then
  INSPECT_JSON=$(docker inspect "$DOCKER")
  MOUNT_LINE=$(docker inspect "$DOCKER" --format \
    '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Type}}|{{.Source}}|{{.Destination}}|{{.Name}}{{end}}{{end}}')
  MOUNT_TYPE="${MOUNT_LINE%%|*}"; REST="${MOUNT_LINE#*|}"
  MOUNT_SRC="${REST%%|*}"; REST="${REST#*|}"
  MOUNT_DST="${REST%%|*}"
  # 记录旧容器状态、镜像、Mounts、端口映射与数据目录（写入宿主机证据）
  {
    echo "{"
    echo " \"container\": \"$DOCKER\","
    echo " \"state\": \"$OLD_STATE\","
    echo " \"image\": \"$(docker inspect "$DOCKER" --format '{{.Config.Image}}')\","
    echo " \"mount_type\": \"$MOUNT_TYPE\","
    echo " \"mount_source\": \"$MOUNT_SRC\","
    echo " \"mount_destination\": \"$MOUNT_DST\","
    echo " \"mysql_data_dir\": \"$MYSQL_DATA_DIR\","
    echo " \"normalized_data_dir\": \"$NORM_DIR\","
    echo " \"ports\": \"$(docker inspect "$DOCKER" --format '{{range $p,$b := .HostConfig.PortBindings}}{{$p}}={{(index $b 0).HostPort}} {{end}}')\","
    echo " \"mounts\": $(echo "$INSPECT_JSON" | python3 -c 'import sys,json;print(json.dumps(json.load(sys.stdin)[0]["Mounts"]))'),"
    echo " \"timestamp\": \"$(date -Iseconds)\""
    echo "}"
  } > "$INSPECT_EVID"
  echo "旧容器状态=$OLD_STATE 镜像=$(docker inspect "$DOCKER" --format '{{.Config.Image}}')"
  echo "真实挂载：type=$MOUNT_TYPE source=$MOUNT_SRC dest=$MOUNT_DST"
  echo "配置数据目录：$MYSQL_DATA_DIR（规范化 $NORM_DIR），已初始化=$INITIALIZED"
  echo "证据：$INSPECT_EVID"
else
  echo "旧容器不存在；数据目录=$MYSQL_DATA_DIR（规范化 $NORM_DIR）已初始化=$INITIALIZED"
fi

# 安全决策（任何无法确定数据位置的情况一律中止，不删除任何东西）
if [ -z "$OLD_STATE" ] && [ "$INITIALIZED" = "0" ]; then
  echo "[DECISION] 无旧容器且数据目录为空 → 允许首次部署"
elif [ -z "$OLD_STATE" ] && [ "$INITIALIZED" = "1" ]; then
  echo "[ABORT] 数据目录已初始化但没有对应容器；不能覆盖已有的 MySQL 数据，需人工确认" >&2; exit 1
elif [ -n "$OLD_STATE" ] && [ "$INITIALIZED" = "0" ]; then
  echo "[ABORT] 旧容器存在但配置的数据目录为空；先确认真实 Mounts 与数据存储位置，不删除容器" >&2; exit 1
elif [ -n "$OLD_STATE" ]; then
  case "$MOUNT_TYPE" in
    bind) ;;
    volume|volume-named)
      echo "[ABORT] /var/lib/mysql 使用命名或匿名 volume（type=$MOUNT_TYPE source=$MOUNT_SRC）；"
      echo "        本脚本只处理 bind mount 到 $NORM_DIR 的情形，不做删除" >&2; exit 1 ;;
    *)
      echo "[ABORT] /var/lib/mysql 挂载类型无法确定（type=$MOUNT_TYPE），可能使用容器可写层；不做删除" >&2; exit 1 ;;
  esac
  NORM_SRC=$(readlink -f "$MOUNT_SRC" 2>/dev/null || echo "$MOUNT_SRC")
  [ "$MOUNT_DST" = "/var/lib/mysql" ] || { echo "[ABORT] 挂载目标不是 /var/lib/mysql" >&2; exit 1; }
  [ "$NORM_SRC" = "$NORM_DIR" ] || {
    echo "[ABORT] 实际挂载源 $NORM_SRC 与 MYSQL_DATA_DIR $NORM_DIR 不一致；不做删除" >&2; exit 1; }
  echo "[DECISION] 旧容器 Mounts 与配置一致、目录已初始化 → 校验凭据并完成备份后才允许替换"
fi

verify_root() {
  docker exec -i "$DOCKER" sh -c "umask 077; cat > $PRE_CNF" <<EOF
[client]
user=root
password="${MYSQL_ROOT_PASS}"
EOF
  docker exec "$DOCKER" chmod 600 "$PRE_CNF"
  for i in $(seq 1 60); do
    if docker exec "$DOCKER" mysqladmin --defaults-extra-file="$PRE_CNF" ping -uroot --silent >/dev/null 2>&1; then break; fi
    sleep 2
  done
  if ! docker exec "$DOCKER" mysql --defaults-extra-file="$PRE_CNF" -N -B -e "SELECT 1" >/dev/null 2>&1; then
    echo "[ABORT] 数据目录已初始化但 root 口令不匹配；不删除容器、不清空数据目录。请核对 MYSQL_ROOT_PASS 后重试。"
    exit 1
  fi
  echo "现有 root 口令校验通过（option file，命令行无口令）"
}

if [ -n "$OLD_STATE" ] && [ "$INITIALIZED" = "1" ]; then
  log "3. 先备份现有库到宿主机持久路径（全部验证通过才允许停止/替换容器）"
  [ "$OLD_STATE" = "running" ] || docker start "$DOCKER" >/dev/null
  verify_root
  mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
  TS=$(date +%Y%m%d%H%M%S)
  BACKUP="${BACKUP_DIR}/pre-rebuild-${DB_NAME}-${TS}.sql.gz"
  docker exec "$DOCKER" mysqldump --defaults-extra-file="$PRE_CNF" \
      --single-transaction --routines --triggers --databases "$DB_NAME" | gzip -9 > "$BACKUP"
  gzip -t "$BACKUP" || { echo "[ABORT] 备份 gzip 校验失败，保留旧容器与数据目录" >&2; exit 1; }
  BSIZE=$(stat -c%s "$BACKUP"); BSHA=$(sha256sum "$BACKUP" | awk '{print $1}')
  [ "$BSIZE" -gt 100000 ] || { echo "[ABORT] 备份体积异常 $BSIZE，保留旧容器与数据目录" >&2; exit 1; }
  cat > "$BACKUP_EVID" <<EOF
{
 "backup_path": "$BACKUP",
 "host_path": true,
 "bytes": $BSIZE,
 "sha256": "$BSHA",
 "timestamp": "$(date -Iseconds)",
 "gzip_test": "PASS",
 "reason": "03-setup-C.sh 替换容器前的强制备份",
 "mount_source_verified": "$NORM_SRC"
}
EOF
  echo "备份成功：$BACKUP  ${BSIZE} 字节  SHA-256 ${BSHA}（证据 $BACKUP_EVID）"
  docker exec "$DOCKER" rm -f "$PRE_CNF" >/dev/null 2>&1 || true
  docker stop "$DOCKER" >/dev/null 2>&1 || true
  docker rm "$DOCKER" >/dev/null
  # 已初始化的数据目录不会再应用 MYSQL_ROOT_PASSWORD，故重建时不传该变量
  docker run -d --name "$DOCKER" --restart unless-stopped \
    -p 3306:3306 \
    -v "${MYSQL_DATA_DIR}":/var/lib/mysql \
    "$MYSQL_IMAGE" \
    --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci \
    --innodb-buffer-pool-size=512M >/dev/null
  echo "容器已用同一数据目录重建（复用已核实的数据目录，不依赖 MYSQL_ROOT_PASSWORD 重置口令）"
else
  log "3. 首次部署：数据目录为空，用受保护 env file 初始化（vFinal 8.4）"
  docker rm -f "$DOCKER" >/dev/null 2>&1 || true
  mkdir -p "$MYSQL_DATA_DIR"
  umask 077
  cat > "$ENV_FILE" <<EOF
MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASS}
MYSQL_DATABASE=${DB_NAME}
EOF
  chmod 600 "$ENV_FILE"
  docker run -d --name "$DOCKER" --restart unless-stopped \
    --env-file "$ENV_FILE" \
    -p 3306:3306 \
    -v "${MYSQL_DATA_DIR}":/var/lib/mysql \
    "$MYSQL_IMAGE" \
    --character-set-server=utf8mb4 --collation-server=utf8mb4_0900_ai_ci \
    --innodb-buffer-pool-size=512M >/dev/null
  rm -f "$ENV_FILE"
  echo "首次初始化完成，宿主机临时 env file 已删除；口令未进入 docker run 命令行参数"
  echo "凭据保护边界：Docker 管理员仍可通过 docker inspect 读取容器环境变量，本脚本不声称对其隐藏口令"
fi

log "4. 等待 MySQL 就绪并校验 root 认证"
verify_root
docker exec "$DOCKER" mysql --version

log "5. 建库、业务账号、监控专用最小权限账号（口令字面量经 sql_quote 转义）"
docker exec -i "$DOCKER" mysql --defaults-extra-file="$PRE_CNF" <<SQL
CREATE DATABASE IF NOT EXISTS \`${DB_NAME}\` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'%' IDENTIFIED WITH mysql_native_password BY '${DB_PASS_SQL}';
ALTER USER '${DB_USER}'@'%' IDENTIFIED WITH mysql_native_password BY '${DB_PASS_SQL}';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'%';
-- 实测当前环境不使用 TLS 连接 exporter，因此不设 REQUIRE SSL；
-- 改为把账号限制在本机环回地址（exporter 从 127.0.0.1 连接），
-- 数据库端口只由 Course 安全组对受控内网放通，不对公网开放 3306。
CREATE USER IF NOT EXISTS '${MYSQLD_EXPORTER_USER}'@'localhost' IDENTIFIED WITH mysql_native_password BY '${EXP_PASS_SQL}';
CREATE USER IF NOT EXISTS '${MYSQLD_EXPORTER_USER}'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '${EXP_PASS_SQL}';
ALTER USER '${MYSQLD_EXPORTER_USER}'@'localhost' IDENTIFIED WITH mysql_native_password BY '${EXP_PASS_SQL}';
ALTER USER '${MYSQLD_EXPORTER_USER}'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '${EXP_PASS_SQL}';
GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO '${MYSQLD_EXPORTER_USER}'@'localhost';
GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO '${MYSQLD_EXPORTER_USER}'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL
echo "监控账号 ${MYSQLD_EXPORTER_USER} 已创建（仅 PROCESS/REPLICATION CLIENT/SELECT，限定本机环回地址）"
docker exec "$DOCKER" rm -f "$PRE_CNF" >/dev/null 2>&1 || true

log "6. 导入实验三数据（备份 -> 导入 -> ANALYZE -> 门禁，由 06-import-db.sh 完成）"
if [ -f "$SQL_FILE" ]; then
  echo "原始数据来源：$SQL_FILE（$(stat -c%s "$SQL_FILE") 字节，SHA-256 $(sha256sum "$SQL_FILE" | awk '{print $1}')）"
  echo "  product.sql 是实验三原始数据来源与哈希证据，03-setup-C.sh 只打印其哈希，不直接导入它"
else
  echo "提示：未找到原始 $SQL_FILE，仅校验/导入转储"
fi
[ -f "$DUMP" ] || { echo "缺少转储 $DUMP，请先上传 04_数据库/oomall_demo.sql.gz"; exit 1; }
echo "  实际导入：$DUMP（可复现 mysqldump 转储，SHA-256 $(sha256sum "$DUMP" | awk '{print $1}')）"
DB_PASSWORD="$DB_PASSWORD" MYSQL_ROOT_PASS="$MYSQL_ROOT_PASS" \
  bash "$(dirname "$0")/06-import-db.sh" "$DUMP"

log "7. exporters（node_exporter / mysqld_exporter 0.15.1）"
for pair in "node_exporter:${NODE_EXPORTER_VER}" "mysqld_exporter:${MYSQLD_EXPORTER_VER}"; do
  name="${pair%%:*}"; ver="${pair#*:}"
  if [ ! -x "${OPT}/${name}/${name}" ]; then
    mkdir -p "${OPT}/${name}"; cd /tmp
    curl -fsSL -o "${name}.tgz" "https://github.com/prometheus/${name}/releases/download/v${ver}/${name}-${ver}.linux-amd64.tar.gz"
    tar -xzf "${name}.tgz" -C /tmp
    install -m 0755 "/tmp/${name}-${ver}.linux-amd64/${name}" "${OPT}/${name}/${name}"
    rm -rf "${name}.tgz" "/tmp/${name}-${ver}.linux-amd64"
  fi
done
id -u node_exporter >/dev/null 2>&1 || useradd --no-create-home --shell /usr/sbin/nologin node_exporter
id -u mysqld_exporter >/dev/null 2>&1 || useradd --no-create-home --shell /usr/sbin/nologin mysqld_exporter

cat > /etc/systemd/system/node_exporter.service <<'EOF'
[Unit]
Description=Node Exporter
After=network.target
[Service]
User=node_exporter
ExecStart=/opt/node_exporter/node_exporter
Restart=always
[Install]
WantedBy=multi-user.target
EOF

# mysqld_exporter 0.15.1 的正式认证方式是 --config.my-cnf 指向 [client] option file；
# 不假定它能识别自定义环境变量 MYSQLD_EXPORTER_PASSWORD，也不把密码写入 ExecStart。
umask 077
cat > "$EXPORTER_CNF" <<EOF
[client]
user=${MYSQLD_EXPORTER_USER}
password=${MYSQLD_EXPORTER_PASSWORD}
EOF
chmod 600 "$EXPORTER_CNF"
chown mysqld_exporter:mysqld_exporter "$EXPORTER_CNF"
# 清理旧版写在 /etc/default 的口令文件（历史遗留，不再被 service 引用）
if [ -f /etc/default/mysqld_exporter ]; then
  shred -u /etc/default/mysqld_exporter >/dev/null 2>&1 || rm -f /etc/default/mysqld_exporter
fi
cat > /etc/systemd/system/mysqld_exporter.service <<EOF
[Unit]
Description=MySQLd Exporter
After=docker.service
[Service]
User=mysqld_exporter
Group=mysqld_exporter
ExecStart=/opt/mysqld_exporter/mysqld_exporter --config.my-cnf=${EXPORTER_CNF} --mysqld.address=127.0.0.1:3306
Restart=always
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now node_exporter >/dev/null 2>&1 || true
systemctl enable --now mysqld_exporter >/dev/null 2>&1 || true

log "8. exporter 实测验证（不能只看 systemctl active）"
METRICS_OK=0
for i in $(seq 1 15); do
  if curl -s --max-time 5 http://127.0.0.1:9104/metrics | grep -q '^mysql_up 1'; then METRICS_OK=1; break; fi
  sleep 2
done
[ "$METRICS_OK" = "1" ] || { echo "[C-FAIL] mysqld_exporter /metrics 未返回 mysql_up 1（检查 --config.my-cnf 账号/来源）"; exit 1; }
echo "curl http://127.0.0.1:9104/metrics → mysql_up 1（真实指标有效）"
systemctl is-active mysqld_exporter
echo "TLS 结论：实测 exporter 经 127.0.0.1 非 TLS 连接且 mysql_up=1；脚本不设 REQUIRE SSL，改用环回地址账号 + 安全组限制受控内网访问"

log "9. 证据"
{
  echo "== hostnamectl =="; hostnamectl | grep -E 'Static hostname|Operating System'
  echo "== cpu/mem =="; nproc; free -h | sed -n 1,2p
  echo "== docker =="; docker version --format 'server={{.Server.Version}}'
  echo "== mysql =="; docker exec "$DOCKER" mysql --version
  echo "== 端口 =="; ss -lntp | grep -E ':3306|:9100|:9104'
  echo "== exporter 版本 =="; "${OPT}/mysqld_exporter/mysqld_exporter" --version 2>/dev/null | head -2
  echo "== mysql_up =="; curl -s http://127.0.0.1:9104/metrics | grep '^mysql_up'
  echo "== exporter 认证 =="; echo "--config.my-cnf=$EXPORTER_CNF (600, mysqld_exporter)"
} | tee /root/lab5-env-C.txt

log "完成：MySQL ${MYSQL_IMAGE} + 库 ${DB_NAME} + 两个 exporter 就绪"
