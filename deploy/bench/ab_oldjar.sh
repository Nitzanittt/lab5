#!/usr/bin/env bash
# 用「整改前源码」构建出来的 jar（Boot 4.1.1 / Java 21）跑同一档，判断吞吐差是否来自构建产物。
# 用法（在 A 上）： JAR=/root/lab5fix/02_源码/jpa/target/productdemojpa-0.0.1-SNAPSHOT.jar bash ab_oldjar.sh <threads> <run_id>
set -Eeuo pipefail
T="${1:-50}"; RID="${2:?run_id}"
B="${B:-172.31.9.91}"; BASE="${BASE:-/root/bench}"; KEY="${KEY:-/root/.ssh/id_b2b}"
JMETER="${JMETER:-/opt/apache-jmeter-5.6.3/bin/jmeter}"
JMETER_JAVA_HOME="${JMETER_JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
JAR="${JAR:?需要 JAR=旧 jar 路径}"
: "${DB_PASSWORD:?需要 DB_PASSWORD}"
OUT="$BASE/results/$RID"; mkdir -p "$OUT"
ssh_b() { ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes root@"$B" "$@"; }

echo "=== 1. 推旧 jar 到 B ==="
ssh_b "mkdir -p /root/lab5deploy"
scp -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes "$JAR" root@"$B":/root/lab5deploy/jpa_old.jar
ssh_b "sha256sum /root/lab5deploy/jpa_old.jar"

echo "=== 2. 创建只依赖旧 jar 的容器（JDK21，端口 8083）==="
ssh_b "docker rm -f lab5-abold >/dev/null 2>&1 || true
docker create --name lab5-abold --restart=no \
  -e TZ=Asia/Shanghai -e DB_HOST=172.31.6.225 -e DB_PORT=3306 -e DB_NAME=oomall_demo \
  -e DB_USERNAME=demouser -e DB_PASSWORD='$DB_PASSWORD' -e SERVER_PORT=8080 \
  -e PRODUCTDEMOJPA_JPA=separate -p 8083:8080 -v /root/lab5deploy/jpa_old.jar:/app.jar:ro \
  eclipse-temurin:21-jre java -Xms512m -Xmx512m -XX:+UseG1GC \
  -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8 -jar /app.jar >/dev/null
docker ps -a --format '{{.Names}}' | grep abold"

echo "=== 3. 运行 ==="
ssh_b "docker stop lab5-jpa lab5-flux lab5-ab21 lab5-abold >/dev/null 2>&1 || true"
ssh_b "docker start lab5-abold >/dev/null"
for i in $(seq 1 60); do curl -sf -o /dev/null --max-time 3 "http://$B:8083/actuator/health" && break; sleep 2; done
echo "[$(date +%H:%M:%S)] health OK, warmup 30s"
JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
"$JMETER" -n -t "$BASE/ReadProduct.jmx" -Jthreads="$T" -Jramp=10 -Jduration=30 \
  -Jhost="$B" -Jport=8083 -Jcsv="$BASE/product_pairs.csv" -l "$OUT/_w_old.jtl" -j "$OUT/_w_old.log" >/dev/null 2>&1
rm -f "$OUT/_w_old.jtl" "$OUT/_w_old.log"
echo "[$(date +%H:%M:%S)] measured 130s"
JAVA_HOME="$JMETER_JAVA_HOME" PATH="$JMETER_JAVA_HOME/bin:$PATH" \
"$JMETER" -n -t "$BASE/ReadProduct.jmx" -Jthreads="$T" -Jramp=10 -Jduration=130 \
  -Jhost="$B" -Jport=8083 -Jcsv="$BASE/product_pairs.csv" -l "$OUT/oldjar_${T}.jtl" -j "$OUT/oldjar_${T}.log" >/dev/null 2>&1
python3 "$BASE/stat.py" "$OUT/oldjar_${T}.jtl" "$OUT/oldjar_${T}.log" 10 130 "$OUT/oldjar_${T}.stat.json"
python3 -c "
import json
d=json.load(open('$OUT/oldjar_${T}.stat.json'))
print('OLDJAR thr=%.2f avg=%.2f p95=%d p99=%d err=%d' % (d['throughput_rps'],d['avg_ms'],d['p95_ms'],d['p99_ms'],d['errors']))
"
ssh_b "P=\$(pgrep -f 'jar /app.jar' | head -1); echo '线程采样:'; ps -L -p \$P -o pcpu,comm --sort=-pcpu | head -6"
ssh_b "docker stop lab5-abold >/dev/null 2>&1 || true"
echo "=== 结束 ==="
