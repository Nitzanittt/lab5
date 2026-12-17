#!/usr/bin/env bash
# ============================================================================
# 实验五 · 服务器 B（应用机）环境安装脚本
# 目标：Ubuntu 22.04 / 2 核 CPU / 2 GiB 内存
# 安装：Docker、node_exporter（供 D 采集主机指标）
# 两个应用版本在这台机器上依次启动，测试期间不同时运行。
# 用法：sudo bash 02-setup-B.sh
# ============================================================================
set -euo pipefail
log() { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
export DEBIAN_FRONTEND=noninteractive
MIRROR="https://mirrors.huaweicloud.com"
OPT=/opt
NODE_EXPORTER_VER="1.8.2"

log "0. 基础信息"
. /etc/os-release; echo "OS=$PRETTY_NAME CPU=$(nproc) MEM=$(free -m | awk '/Mem:/{print $2}')MB"

log "1. apt 镜像 + 基础包"
if ! grep -q "mirrors.huaweicloud.com" /etc/apt/sources.list 2>/dev/null; then
  cp /etc/apt/sources.list "/etc/apt/sources.list.bak.$(date +%s)" 2>/dev/null || true
  sed -i "s|http://archive.ubuntu.com/ubuntu|${MIRROR}/ubuntu|g; s|http://security.ubuntu.com/ubuntu|${MIRROR}/ubuntu|g" /etc/apt/sources.list 2>/dev/null || true
fi
apt-get update -qq
apt-get install -y -qq curl wget tar ca-certificates jq >/dev/null

log "2. 安装 Docker"
if ! command -v docker >/dev/null 2>&1; then
  apt-get install -y -qq docker.io >/dev/null
fi
systemctl enable --now docker
echo "Docker 来源=Ubuntu docker.io 仓库；实测版本记录如下，不在报告中无证据写死版本"
docker version
docker info --format '{{.ServerVersion}} storage={{.Driver}} cgroup={{.CgroupDriver}}'

log "3. Docker 镜像加速（仅当直连 Docker Hub 失败时才依赖）"
mkdir -p /etc/docker
if [ ! -f /etc/docker/daemon.json ]; then
  cat > /etc/docker/daemon.json <<'EOF'
{
  "registry-mirrors": ["https://mirrors.huaweicloud.com"],
  "log-driver": "json-file",
  "log-opts": {"max-size": "50m", "max-file": "3"}
}
EOF
  systemctl restart docker || true
fi

log "4. 安装 node_exporter（D 从这里采集 B 的主机指标）"
if [ ! -x "${OPT}/node_exporter/node_exporter" ]; then
  mkdir -p "${OPT}/node_exporter"
  cd /tmp
  curl -fsSL -o ne.tar.gz "https://github.com/prometheus/node_exporter/releases/download/v${NODE_EXPORTER_VER}/node_exporter-${NODE_EXPORTER_VER}.linux-amd64.tar.gz"
  tar -xzf ne.tar.gz -C /tmp
  install -m 0755 "/tmp/node_exporter-${NODE_EXPORTER_VER}.linux-amd64/node_exporter" "${OPT}/node_exporter/node_exporter"
  rm -rf ne.tar.gz "/tmp/node_exporter-${NODE_EXPORTER_VER}.linux-amd64"
fi
id -u node_exporter >/dev/null 2>&1 || useradd --no-create-home --shell /usr/sbin/nologin node_exporter
cat > /etc/systemd/system/node_exporter.service <<'EOF'
[Unit]
Description=Node Exporter
After=network.target
[Service]
User=node_exporter
ExecStart=/opt/node_exporter/node_exporter --collector.systemd=false
Restart=always
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now node_exporter
sleep 1
curl -s http://127.0.0.1:9100/metrics | head -3

log "5. 工作目录（JAR、日志、CSV 都放这里）"
mkdir -p /root/lab5/{jars,logs,run}
chmod 755 /root/lab5

log "6. 版本证据"
{
  echo "== B host =="; hostname; . /etc/os-release; echo "$PRETTY_NAME"
  echo "== cpu =="; lscpu | grep -E "^CPU\(s\)|Model name"
  echo "== mem =="; free -h
  echo "== docker =="; docker version
  echo "== docker inspect cgroup =="; docker info --format '{{.CgroupDriver}} {{.CgroupVersion}}'
  echo "== node_exporter =="; /opt/node_exporter/node_exporter --version 2>&1 | head -2
} | tee /root/lab5-env-B.txt

log "完成：B 环境就绪，证据 /root/lab5-env-B.txt"
