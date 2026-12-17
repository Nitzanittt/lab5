#!/usr/bin/env bash
# ============================================================================
# 实验五 · 服务器 A（压力机）环境安装脚本（从零可复现）
# 目标：Ubuntu 22.04 / 2 核 CPU / 2 GiB 内存（系统可见内存约 1771 MiB）
# 安装：JDK 17、Maven 3.6.3、Git、JMeter 5.6.3
#
# 版本/路径策略（与正式批次 meta、.env.example、run_one.sh、verify_all.py 完全一致）：
#   * 系统默认 java / 构建 JAVA_HOME / JMeter JAVA_HOME 统一 JDK 17
#     （/usr/lib/jvm/java-17-openjdk-amd64）
#   * 两个工程 java.version=17、Spring Boot 4.1.2；build-all.sh 显式用 JDK 17
#   * 没有模块要求 JDK 21，干净部署脚本不再安装 JDK 21，也不存在
#     "WebFlux 必须用 JDK 21 构建"的说法
#   * Maven 固定 3.6.3（当前正式实验实测版本），不使用 3.9.9
#   * JMeter 解压后保留原版本目录 /opt/apache-jmeter-5.6.3，不再 mv 到 /opt/jmeter
#
# 用法：sudo bash 01-setup-A.sh
# ============================================================================
set -euo pipefail

log() { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

export DEBIAN_FRONTEND=noninteractive
MIRROR="https://mirrors.huaweicloud.com"
MVN_VER="3.6.3"
JMETER_VER="5.6.3"
JAVA_HOME_DIR=/usr/lib/jvm/java-17-openjdk-amd64
JMETER_HOME=/opt/apache-jmeter-5.6.3
MVN_HOME=/opt/maven

log "0. 基础信息"
. /etc/os-release
echo "OS=$PRETTY_NAME  CPU=$(nproc)  MEM=$(free -m | awk '/Mem:/{print $2}')MB"
lscpu | sed -n '1,8p'

log "1. 配置 apt 镜像（华为云内网更快）"
if [ -f /etc/apt/sources.list ] && ! grep -q "mirrors.huaweicloud.com" /etc/apt/sources.list; then
  cp /etc/apt/sources.list "/etc/apt/sources.list.bak.$(date +%s)"
  sed -i "s|http://archive.ubuntu.com/ubuntu|${MIRROR}/ubuntu|g; s|http://security.ubuntu.com/ubuntu|${MIRROR}/ubuntu|g" /etc/apt/sources.list
fi
apt-get update -qq

log "2. 安装基础包（JDK 17 为系统默认 Java）"
apt-get install -y -qq curl wget unzip tar git jq vim htop sysstat net-tools \
  openjdk-17-jdk-headless >/dev/null

log "3. 安装 Maven ${MVN_VER}（当前正式实验实测版本）"
if [ ! -x "${MVN_HOME}/bin/mvn" ]; then
  cd /tmp
  curl -fsSL -o maven.tar.gz "${MIRROR}/apache/maven/maven-3/${MVN_VER}/binaries/apache-maven-${MVN_VER}-bin.tar.gz" \
    || curl -fsSL -o maven.tar.gz "https://archive.apache.org/dist/maven/maven-3/${MVN_VER}/binaries/apache-maven-${MVN_VER}-bin.tar.gz"
  mkdir -p "${MVN_HOME}"
  tar -xzf maven.tar.gz -C "${MVN_HOME}" --strip-components=1
  rm -f maven.tar.gz
fi

log "4. 安装 JMeter ${JMETER_VER}（保留原版本目录 ${JMETER_HOME}）"
if [ ! -x "${JMETER_HOME}/bin/jmeter" ]; then
  cd /tmp
  curl -fsSL -o jmeter.tgz "${MIRROR}/apache/jmeter/binaries/apache-jmeter-${JMETER_VER}.tgz" \
    || curl -fsSL -o jmeter.tgz "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-${JMETER_VER}.tgz"
  tar -xzf jmeter.tgz -C /opt
  rm -f jmeter.tgz
fi
[ -x "${JMETER_HOME}/bin/jmeter" ] || { echo "JMeter 安装后未找到 ${JMETER_HOME}/bin/jmeter"; exit 1; }

log "5. 环境变量：系统默认 java / 构建 JAVA_HOME / JMeter JAVA_HOME 统一 JDK 17"
cat > /etc/profile.d/lab5.sh <<EOF
export JAVA_HOME=${JAVA_HOME_DIR}
export M2_HOME=${MVN_HOME}
export JMETER_HOME=${JMETER_HOME}
export PATH=\$JAVA_HOME/bin:\$M2_HOME/bin:\$JMETER_HOME/bin:\$PATH
export JVM_ARGS="-Xms512m -Xmx1024m"
EOF
chmod +x /etc/profile.d/lab5.sh

log "6. Maven 镜像与本地仓库"
mkdir -p /root/.m2
cat > /root/.m2/settings.xml <<'EOF'
<settings xmlns="http://maven.apache.org/SETTINGS/1.0.0">
  <mirrors>
    <mirror>
      <id>huaweicloud</id>
      <mirrorOf>central</mirrorOf>
      <url>https://mirrors.huaweicloud.com/repository/maven/</url>
    </mirror>
  </mirrors>
</settings>
EOF

log "7. 逐项版本核对（真实退出码，不用 || true 吞失败）"
export JAVA_HOME="$JAVA_HOME_DIR"
export PATH="$JAVA_HOME/bin:${MVN_HOME}/bin:${JMETER_HOME}/bin:$PATH"
chk() { if "$@" >/tmp/lab5-chk.out 2>&1; then echo "  [OK] $* → $(head -1 /tmp/lab5-chk.out)"; else echo "  [FAIL] $*"; cat /tmp/lab5-chk.out; return 1; fi; }
chk java -version
chk "$JAVA_HOME_DIR/bin/java" -version
chk mvn -version
chk "${JMETER_HOME}/bin/jmeter" --version
chk git --version
grep -q "17" < <(java -version 2>&1 | head -1) || { echo "[FAIL] 系统默认 java 不是 17"; exit 1; }
mvn -version 2>&1 | grep -q "Apache Maven ${MVN_VER}" || { echo "[FAIL] Maven 不是 ${MVN_VER}"; exit 1; }
"${JMETER_HOME}/bin/jmeter" --version 2>&1 | grep -q "${JMETER_VER}" || { echo "[FAIL] JMeter 不是 ${JMETER_VER}"; exit 1; }
export JMETER_JAVA_HOME="$JAVA_HOME_DIR"
echo "运行时 Java=17  Maven=${MVN_VER}  JMeter=${JMETER_VER}  JMETER_HOME=${JMETER_HOME}"

log "8. 写出版本证据"
{
  echo "== A host =="; hostname; . /etc/os-release; echo "$PRETTY_NAME"
  echo "== cpu =="; lscpu | grep -E "^CPU\(s\)|Model name|Thread|Core"
  echo "== mem =="; free -h; grep MemTotal /proc/meminfo
  echo "== java17 (系统默认 + 构建 + JMeter) =="; java -version 2>&1
  echo "== maven =="; mvn -v
  echo "== git =="; git --version
  echo "== jmeter =="; "${JMETER_HOME}/bin/jmeter" --version 2>&1 | head -8
  echo "== JMETER_HOME =="; echo "$JMETER_HOME"
} | tee /root/lab5-env-A.txt

log "完成：A 环境就绪，证据 /root/lab5-env-A.txt"
