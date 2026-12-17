#!/usr/bin/env bash
# ============================================================================
# 实验五 · 在 C 上重建 oomall_demo（先备份到宿主机 -> 导入 -> ANALYZE -> 全项门禁）
#
# 用法（在 C 上）：
#   export MYSQL_ROOT_PASS='...'  DB_PASSWORD='...'
#   bash 06-import-db.sh /root/oomall_demo.sql.gz
#   可选：DB_NAME DB_USER DOCKER SKIP_HASH=1 BACKUP_DIR
#
# 最后一轮整改：
#   1. 变量名与 .env.example / 05-deploy-B.sh 统一：DB_PASSWORD（不再有 DB_PASS）
#   2. 所有 MySQL 客户端认证改走容器内 600 权限的 client option file，
#      口令经 stdin 写入，不出现在 docker exec / mysql 的命令行参数与日志中
#   3. 备份流直接输出到 C 机宿主机持久目录 /root/lab5-backups/，
#      --single-transaction + gzip -t + SHA-256 + 非零大小检查，验证成功才 DROP
#   4. 备份路径/字节/SHA-256/时间戳写入 JSON 证据
#   5. ANALYZE TABLE 不吞失败；索引/外键/字段/行数/关键记录逐项门禁
#   6. 任一门禁失败退出 1，保留证据文件
# ============================================================================
set -Eeuo pipefail
trap 'echo "[DB-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR
log() { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

DUMP="${1:-/root/oomall_demo.sql.gz}"
DB_NAME="${DB_NAME:-oomall_demo}"
DB_USER="${DB_USER:-demouser}"
: "${DB_PASSWORD:?必须用环境变量 DB_PASSWORD 提供应用数据库口令（不设默认值）}"
: "${MYSQL_ROOT_PASS:?必须用环境变量 MYSQL_ROOT_PASS 提供 root 口令（不设默认值）}"
DOCKER="${DOCKER:-lab5-mysql}"
BACKUP_DIR="${BACKUP_DIR:-/root/lab5-backups}"
CLIENT_CNF=/root/.lab5-my.cnf
APP_CNF=/root/.lab5-app-my.cnf
EXPECT_SHA="d76f179019285a50afadb61e2b6eb01a38b672a1b9d970ccfb00b81064721150"
EVID="${EVID:-/root/lab5-db-evidence-C.txt}"
BACKUP_EVID="${BACKUP_EVID:-/root/lab5-db-backup.json}"

cleanup() {
  docker exec "$DOCKER" sh -c "rm -f $CLIENT_CNF $APP_CNF" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# SQL 字符串字面量可靠转义（vFinal 8.5）：口令含单引号/反斜杠时不破坏 SQL 语法。
# MySQL 默认启用反斜杠转义（未启用 NO_BACKSLASH_ESCAPES），故 \ -> \\，' -> \'。
sql_quote() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e "s/'/\\\\'/g"
}
# MySQL client option file 的 password="..." 值：反斜杠与双引号需转义。
cnf_quote() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}
DB_PASS_SQL=$(sql_quote "$DB_PASSWORD")
ROOT_PASS_CNF=$(cnf_quote "$MYSQL_ROOT_PASS")
APP_PASS_CNF=$(cnf_quote "$DB_PASSWORD")

# SKIP_HASH=1 只允许用于明确的隔离测试，正式恢复不得跳过 dump 哈希（vFinal 8.5）
if [ "${SKIP_HASH:-0}" = "1" ]; then
  if [ "${LAB5_ISOLATED_TEST:-0}" != "1" ]; then
    echo "[ABORT] SKIP_HASH=1 只能在隔离测试中使用，须同时显式 LAB5_ISOLATED_TEST=1；正式恢复不得跳过 dump 哈希" >&2
    exit 1
  fi
  echo "[ISOLATED-TEST] 跳过 dump 哈希（仅隔离测试；正式恢复禁用）"
fi

[ -f "$DUMP" ] || { echo "找不到转储文件：$DUMP"; exit 1; }
docker ps --format '{{.Names}}' | grep -qx "$DOCKER" || { echo "容器 $DOCKER 不存在或未运行"; exit 1; }

log "0. 认证准备：容器内临时 client option file（口令经 stdin 写入，不进命令行参数）"
# umask 077 + cat 从 stdin 读，密码不会出现在 ps / shell 命令参数中
docker exec -i "$DOCKER" sh -c "umask 077; cat > $CLIENT_CNF" <<EOF
[client]
user=root
password="${ROOT_PASS_CNF}"
EOF
docker exec "$DOCKER" chmod 600 "$CLIENT_CNF"
MY() { docker exec -i "$DOCKER" mysql --defaults-extra-file="$CLIENT_CNF" "$@"; }
Q() { MY -N -B -e "$1"; }
# 认证自检：失败立即中止，绝不静默继续
MY -N -B -e "SELECT VERSION();" >/dev/null
echo "root 认证成功（option file，命令行无口令）"

log "1. 校验转储"
echo "文件: $DUMP ($(stat -c%s "$DUMP") 字节)"
GOT_SHA=$(sha256sum "$DUMP" | awk '{print $1}'); echo "SHA-256: $GOT_SHA"
if [ "${SKIP_HASH:-0}" != "1" ] && [ "$GOT_SHA" != "$EXPECT_SHA" ]; then
  echo "转储哈希与预期不一致（预期 $EXPECT_SHA）"; exit 1
fi
docker exec "$DOCKER" mysql --version

log "2. 备份现有库到宿主机持久路径（验证成功后才允许 DROP）"
TABLES=$(Q "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='${DB_NAME}'")
mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
BACKUP=""
if [ "${TABLES:-0}" -gt 0 ]; then
  TS=$(date +%Y%m%d%H%M%S)
  BACKUP="${BACKUP_DIR}/backup-${DB_NAME}-${TS}.sql.gz"
  # mysqldump 输出经管道流到宿主机，不在容器内留临时文件
  docker exec "$DOCKER" mysqldump --defaults-extra-file="$CLIENT_CNF" \
      --single-transaction --routines --triggers --databases "$DB_NAME" | gzip -9 > "$BACKUP"
  gzip -t "$BACKUP" || { echo "备份 gzip 完整性检查失败，中止"; exit 1; }
  BSIZE=$(stat -c%s "$BACKUP")
  BSHA=$(sha256sum "$BACKUP" | awk '{print $1}')
  [ "$BSIZE" -gt 100000 ] || { echo "备份体积异常（$BSIZE），中止"; exit 1; }
  echo "备份（宿主机）：$BACKUP  ${BSIZE} 字节  SHA-256 ${BSHA}"
  cat > "$BACKUP_EVID" <<EOF
{
 "backup_path": "$BACKUP",
 "host_path": true,
 "bytes": $BSIZE,
 "sha256": "$BSHA",
 "timestamp": "$(date -Iseconds)",
 "mysqldump_args": "--single-transaction --routines --triggers --databases ${DB_NAME}",
 "gzip_test": "PASS",
 "database": "$DB_NAME"
}
EOF
  echo "备份证据：$BACKUP_EVID"
else
  echo "库 ${DB_NAME} 不存在或为空，无需备份（首次导入）"
  echo '{"backup_path": null, "reason": "库为空，首次导入无需备份", "timestamp": "'"$(date -Iseconds)"'"}' > "$BACKUP_EVID"
fi

log "3. 建库建账号"
MY <<SQL
CREATE DATABASE IF NOT EXISTS \`${DB_NAME}\` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'%' IDENTIFIED WITH mysql_native_password BY '${DB_PASS_SQL}';
ALTER USER '${DB_USER}'@'%' IDENTIFIED WITH mysql_native_password BY '${DB_PASS_SQL}';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'%';
FLUSH PRIVILEGES;
SQL

log "4. 导入（只 DROP 本库三张业务表）"
MY -e "DROP TABLE IF EXISTS \`${DB_NAME}\`.goods_goods, \`${DB_NAME}\`.goods_onsale, \`${DB_NAME}\`.goods_product;"
gunzip -c "$DUMP" | MY "$DB_NAME"

log "5. ANALYZE TABLE（结果必须全为 OK，不允许吞失败）"
ANALYZE_OUT=$(MY -N -B -e \
  "ANALYZE TABLE \`${DB_NAME}\`.goods_product, \`${DB_NAME}\`.goods_onsale, \`${DB_NAME}\`.goods_goods;")
echo "$ANALYZE_OUT"
BAD=$(echo "$ANALYZE_OUT" | awk -F'\t' '$3!="status" || $4!="OK"' | wc -l)
[ "$BAD" -eq 0 ] || { echo "ANALYZE 有失败行（$BAD）"; exit 1; }

log "6. 门禁校验"
FAIL=0
chk() { if [ "$2" = "$3" ]; then echo "  [OK]   $1 = $2"; else echo "  [FAIL] $1 = $2（期望 $3）"; FAIL=1; fi; }

{
  echo "=== 版本 ==="; Q "SELECT VERSION(), @@sql_mode, @@time_zone"
  echo "=== 行数 ==="
  Q "SELECT 'goods_product',COUNT(*) FROM ${DB_NAME}.goods_product UNION ALL SELECT 'goods_onsale',COUNT(*) FROM ${DB_NAME}.goods_onsale UNION ALL SELECT 'goods_goods',COUNT(*) FROM ${DB_NAME}.goods_goods"
  echo "=== 索引 ==="
  Q "SELECT TABLE_NAME,INDEX_NAME,COLUMN_NAME,NON_UNIQUE FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='${DB_NAME}' ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX"
  echo "=== 外键 ==="
  Q "SELECT CONSTRAINT_NAME,TABLE_NAME,COLUMN_NAME,REFERENCED_TABLE_NAME,REFERENCED_COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA='${DB_NAME}' AND REFERENCED_TABLE_NAME IS NOT NULL ORDER BY CONSTRAINT_NAME"
  echo "=== 关键列定义 ==="
  Q "SELECT TABLE_NAME,COLUMN_NAME,COLUMN_TYPE,IS_NULLABLE,COLUMN_DEFAULT,EXTRA FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='${DB_NAME}' AND TABLE_NAME IN ('goods_product','goods_onsale','goods_goods') ORDER BY TABLE_NAME,ORDINAL_POSITION"
  echo "=== 商品 1550 ==="; Q "SELECT id,shop_id,free_threshold FROM ${DB_NAME}.goods_product WHERE id=1550"
  echo "=== 有效在售数 ==="; Q "SELECT COUNT(*) FROM ${DB_NAME}.goods_onsale WHERE begin_time<NOW() AND end_time>NOW()"
  echo "=== EXPLAIN 四条业务 SQL（rows 为优化器估算，不是实际扫描行数；未执行 EXPLAIN ANALYZE） ==="
  Q "EXPLAIN SELECT * FROM ${DB_NAME}.goods_product WHERE id=1550"
  Q "EXPLAIN SELECT * FROM ${DB_NAME}.goods_onsale WHERE product_id=1550 AND begin_time<NOW() AND end_time>NOW() ORDER BY end_time DESC LIMIT 100"
  Q "EXPLAIN SELECT * FROM ${DB_NAME}.goods_goods WHERE product_id=1550 ORDER BY id"
  Q "EXPLAIN SELECT * FROM ${DB_NAME}.goods_product WHERE id IN (4971,4315,3671,3535,3056,2929,2439,2358,2079) ORDER BY id"
} | tee "$EVID"

N_PROD=$(Q "SELECT COUNT(*) FROM ${DB_NAME}.goods_product")
N_SALE=$(Q "SELECT COUNT(*) FROM ${DB_NAME}.goods_onsale")
N_GOODS=$(Q "SELECT COUNT(*) FROM ${DB_NAME}.goods_goods")
IDX_ON_SALE=$(Q "SELECT COUNT(*) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='${DB_NAME}' AND TABLE_NAME='goods_onsale' AND COLUMN_NAME='product_id'")
IDX_GOODS_P=$(Q "SELECT COUNT(*) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='${DB_NAME}' AND TABLE_NAME='goods_goods' AND COLUMN_NAME='product_id'")
IDX_GOODS_R=$(Q "SELECT COUNT(*) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='${DB_NAME}' AND TABLE_NAME='goods_goods' AND COLUMN_NAME='relate_product_id'")
FK=$(Q "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA='${DB_NAME}' AND REFERENCED_TABLE_NAME IS NOT NULL")
FT=$(Q "SELECT free_threshold FROM ${DB_NAME}.goods_product WHERE id=1550")
SHOP=$(Q "SELECT shop_id FROM ${DB_NAME}.goods_product WHERE id=1550")

echo "--- 断言 ---"
chk "goods_product 行数" "$N_PROD" "3912"
chk "goods_onsale 行数" "$N_SALE" "3914"
chk "goods_goods 行数" "$N_GOODS" "30660"
chk "goods_onsale(product_id) 索引" "$IDX_ON_SALE" "1"
chk "goods_goods(product_id) 索引" "$IDX_GOODS_P" "1"
chk "goods_goods(relate_product_id) 索引" "$IDX_GOODS_R" "1"
chk "外键约束条数" "$FK" "3"
chk "商品1550 shop_id" "$SHOP" "10"
chk "商品1550 free_threshold" "$FT" "0"

BADTYPE=$(Q "SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='${DB_NAME}'
  AND TABLE_NAME IN ('goods_product','goods_onsale','goods_goods')
  AND COLUMN_NAME IN ('id','shop_id','product_id','relate_product_id','free_threshold')
  AND COLUMN_TYPE <> 'int unsigned'")
chk "整型列均为 int unsigned（不符数）" "$BADTYPE" "0"
BADTIME=$(Q "SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='${DB_NAME}'
  AND TABLE_NAME='goods_onsale' AND COLUMN_NAME IN ('begin_time','end_time') AND COLUMN_TYPE <> 'timestamp'")
chk "begin_time/end_time 为 timestamp（不符数）" "$BADTIME" "0"

[ "$FAIL" = "0" ] || { echo "门禁未通过，见 $EVID"; exit 1; }

log "7. 应用账号连通性（独立 option file，口令不进命令行）"
docker exec -i "$DOCKER" sh -c "umask 077; cat > $APP_CNF" <<EOF
[client]
user=${DB_USER}
password="${APP_PASS_CNF}"
EOF
docker exec "$DOCKER" chmod 600 "$APP_CNF"
docker exec "$DOCKER" mysql --defaults-extra-file="$APP_CNF" -h 127.0.0.1 -N -B \
  -e "SELECT COUNT(*) FROM ${DB_NAME}.goods_product;" \
  | sed 's/^/  应用账号查询行数 = /'

log "完成：库 ${DB_NAME} 就绪；备份证据 $BACKUP_EVID；门禁证据 $EVID"
