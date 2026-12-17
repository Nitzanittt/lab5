#!/usr/bin/env bash
# ============================================================================
# 实验五 · D 机（监控）环境脚本
# 目标：从零重建与 2026-12-13 实际运行完全一致的 Prometheus
#   - 镜像 prom/prometheus:v2.54.1（固定版本，不用 latest）
#   - 宿主机端口 19090 -> 容器 9090（9090 在本环境被占用，故映射 19090）
#   - scrape_interval = 1s（与报告口径一致）
#   - 7 个 target：4 台主机（标签 A-compiler/B-app/C-db/D-monitor）+ 2 个应用 + 1 个 MySQL exporter
#   - 不配置 Prometheus 自身 target（应用依次运行，未运行的显示 DOWN 属正常）
#
# 用法（在 D 上）：bash 04-setup-D.sh
# 可选环境变量：A_IP B_IP C_IP D_IP JPA_PORT FLUX_PORT PROM_PORT
# 依赖：无。脚本自身完成 Docker 安装与启动，D 机可从干净 Ubuntu 独立部署。
# Docker 来源：Ubuntu 仓库 docker.io（与 B/C 一致），实测版本记入证据，不写死 29.10.2；
#             不会覆盖已存在的 /etc/docker/daemon.json。
# ============================================================================
set -Eeuo pipefail
trap 'echo "[D-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR
log() { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

export DEBIAN_FRONTEND=noninteractive
OPT=/opt
PROM_IMAGE="prom/prometheus:v2.54.1"
PROM_PORT="${PROM_PORT:-19090}"
NODE_EXPORTER_VER="1.8.2"
A_IP="${A_IP:-172.31.6.101}"
B_IP="${B_IP:-172.31.9.91}"
C_IP="${C_IP:-172.31.6.225}"
D_IP="${D_IP:-172.31.6.72}"
JPA_PORT="${JPA_PORT:-8081}"
FLUX_PORT="${FLUX_PORT:-8082}"

log "0. 基础信息"
. /etc/os-release; echo "OS=$PRETTY_NAME CPU=$(nproc) MEM=$(free -m | awk '/Mem:/{print $2}')MB"

log "0.1 Docker 安装与启动（D 机独立从零部署，不依赖 B 机脚本）"
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -qq
  apt-get install -y -qq docker.io >/dev/null
fi
systemctl enable --now docker
echo "实测 Docker server = $(docker version --format '{{.Server.Version}}')（Ubuntu docker.io 仓库）"
docker version --format 'client={{.Client.Version}} server={{.Server.Version}}'

log "1. node_exporter（采集 D 自身，systemd 托管）"
if [ ! -x "${OPT}/node_exporter/node_exporter" ]; then
  mkdir -p "${OPT}/node_exporter"; cd /tmp
  curl -fsSL -o ne.tgz "https://github.com/prometheus/node_exporter/releases/download/v${NODE_EXPORTER_VER}/node_exporter-${NODE_EXPORTER_VER}.linux-amd64.tar.gz"
  tar -xzf ne.tgz -C /tmp
  install -m 0755 "/tmp/node_exporter-${NODE_EXPORTER_VER}.linux-amd64/node_exporter" "${OPT}/node_exporter/node_exporter"
  rm -rf ne.tgz "/tmp/node_exporter-${NODE_EXPORTER_VER}.linux-amd64"
fi
id -u node_exporter >/dev/null 2>&1 || useradd --no-create-home --shell /usr/sbin/nologin node_exporter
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
systemctl daemon-reload
systemctl enable --now node_exporter >/dev/null 2>&1
systemctl is-active node_exporter

log "2. 生成 prometheus.yml（1s 抓取，7 个 target）"
cat > "${OPT}/prometheus.yml" <<EOF
global:
  scrape_interval: 1s
  evaluation_interval: 1s
scrape_configs:
  - job_name: node
    static_configs:
      - targets: ['${A_IP}:9100']
        labels: {host: A-compiler}
      - targets: ['${B_IP}:9100']
        labels: {host: B-app}
      - targets: ['${C_IP}:9100']
        labels: {host: C-db}
      - targets: ['${D_IP}:9100']
        labels: {host: D-monitor}
  - job_name: lab5-jpa
    metrics_path: /actuator/prometheus
    static_configs:
      - targets: ['${B_IP}:${JPA_PORT}']
  - job_name: lab5-flux
    metrics_path: /actuator/prometheus
    static_configs:
      - targets: ['${B_IP}:${FLUX_PORT}']
  - job_name: lab5-mysql
    static_configs:
      - targets: ['${C_IP}:9104']
EOF
docker run --rm -v "${OPT}/prometheus.yml":/etc/prometheus/prometheus.yml:ro \
  --entrypoint promtool "$PROM_IMAGE" check config /etc/prometheus/prometheus.yml

log "3. 启动 Prometheus（${PROM_IMAGE}，宿主机 ${PROM_PORT}）"
mkdir -p "${OPT}/prom-data"
docker rm -f prometheus >/dev/null 2>&1 || true
docker run -d --name prometheus --restart unless-stopped \
  -p "${PROM_PORT}":9090 \
  -v "${OPT}/prometheus.yml":/etc/prometheus/prometheus.yml:ro \
  -v "${OPT}/prom-data":/prometheus \
  "$PROM_IMAGE" \
  --config.file=/etc/prometheus/prometheus.yml \
  --storage.tsdb.path=/prometheus \
  --storage.tsdb.retention.time=15d \
  --web.enable-lifecycle >/dev/null

log "4. Ready 检查（必须显式记录 READY 状态，未就绪非 0 退出）"
READY=0
for i in $(seq 1 30); do
  if curl -sf -o /dev/null --max-time 5 "http://127.0.0.1:${PROM_PORT}/-/ready"; then READY=1; break; fi
  sleep 2
done
[ "$READY" = "1" ] || { echo "[D-FAIL] Prometheus 30 次检查后仍未 Ready" >&2; exit 1; }
echo "READY=1"
READY_HTTP=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://127.0.0.1:${PROM_PORT}/-/ready")
[ "$READY_HTTP" = "200" ] || { echo "[D-FAIL] Ready 端点 HTTP=$READY_HTTP（应为 200）" >&2; exit 1; }
echo "/-/ready HTTP=$READY_HTTP"

log "5. 七个 target 完整性（预期集合与实际集合比较；不要求 7/7 全 UP）"
sleep 8
curl -s --max-time 10 "http://127.0.0.1:${PROM_PORT}/api/v1/targets" \
  > /root/lab5-prom-targets.json
python3 - <<'PY' || exit 1
import json, sys
p = "/root/lab5-prom-targets.json"
d = json.load(open(p, encoding="utf-8"))
if d.get("status") != "success":
    print("[D-FAIL] /api/v1/targets 返回 status=%s" % d.get("status")); sys.exit(1)
targets = (d.get("data") or {}).get("activeTargets") or []
print("target 总数 =", len(targets))
need_jobs = {"lab5-jpa", "lab5-flux", "lab5-mysql"}
need_nodes = {"A-compiler", "B-app", "C-db", "D-monitor"}
seen, dup, bad = [], [], []
node_hosts = set()
for t in targets:
    lb = t.get("labels") or {}
    key = (lb.get("job"), lb.get("instance"))
    if key in seen: dup.append(str(key))
    seen.append(key)
    job, health = lb.get("job"), t.get("health")
    print("  %-12s %-28s %-6s host=%s" % (job, lb.get("instance", ""), health, lb.get("host", "")))
    if job == "node":
        node_hosts.add(lb.get("host"))
        if health != "up": bad.append("node/%s DOWN" % lb.get("host"))
    elif job == "lab5-mysql":
        if health != "up": bad.append("lab5-mysql DOWN")
    elif job in ("lab5-jpa", "lab5-flux"):
        if health == "down":
            print("     应用未启动，%s DOWN 属预期（严格依次运行）" % job)
if len(targets) != 7: bad.append("target 总数 %d != 7" % len(targets))
if dup: bad.append("重复 target：%s" % dup)
missing = []
for j in ("lab5-jpa", "lab5-flux", "lab5-mysql"):
    if not any(k[0] == j for k in seen): missing.append(j)
if node_hosts != need_nodes: missing.append("node host 集合 %s != %s" % (sorted(node_hosts), sorted(need_nodes)))
if missing: bad.append("缺必需 target：" + "、".join(missing))
extra = [str(k) for k in seen if k[0] not in need_jobs | {"node"}]
if extra: bad.append("存在非手册 target（如 lab5-jpa-join）：%s" % extra)
if bad:
    print("[D-FAIL] " + "; ".join(bad)); sys.exit(1)
print("D-TARGETS-OK：7 个 target 齐全、无重复；4 个 node 与 MySQL 均 UP；未运行应用 DOWN 属预期")
PY

log "6. 保存环境证据"
{
  echo "== hostnamectl =="; hostnamectl | grep -E 'Static hostname|Operating System|Kernel'
  echo "== cpu/mem =="; nproc; free -h | sed -n 1,2p
  echo "== docker =="; docker version --format 'client={{.Client.Version}} server={{.Server.Version}}'
  echo "== prometheus =="; docker exec prometheus prometheus --version | head -2
  echo "== node_exporter =="; "${OPT}/node_exporter/node_exporter" --version | head -2
  echo "== 端口 =="; ss -lntp | grep -E ":${PROM_PORT}|:9100"
  echo "== prometheus.yml =="; cat "${OPT}/prometheus.yml"
  echo "== ready =="; echo "READY=1 HTTP=200"
  echo "== targets 检查结果 =="; python3 - <<'PY'
import json
d = json.load(open("/root/lab5-prom-targets.json", encoding="utf-8"))
print("api_status =", d.get("status"), " total =", len(d["data"]["activeTargets"]))
for t in d["data"]["activeTargets"]:
    lb = t.get("labels") or {}
    print("  %-12s %-28s %-6s host=%s" % (lb.get("job"), lb.get("instance", ""), t.get("health"), lb.get("host", "")))
PY
} | tee /root/lab5-env-D.txt

log "完成：Prometheus 已就绪（${PROM_PORT}），配置与 target 已写入 /root/lab5-env-D.txt"
