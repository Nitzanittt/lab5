#!/usr/bin/env bash
# 对比两种身份头负载：平台管理员固定 departId=0（旧 JMX） vs 店铺管理员 departId=shop_id（整改后 JMX）。
# 目的：判断"同码同机同库却差 2 倍"是否由压测负载本身（身份头）造成。
set -Eeuo pipefail
B="${B:-172.31.9.91}"; BASE="${BASE:-/root/bench}"; KEY="${KEY:-/root/.ssh/id_b2b}"
JMETER="${JMETER:-/opt/apache-jmeter-5.6.3/bin/jmeter}"
JM="${JMETER_JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
T="${T:-50}"; D="${D:-40}"
ssh_b() { ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=yes root@"$B" "$@"; }

for spec in "old:/root/lab5/ReadProduct.jmx" "new:/root/bench/ReadProduct.jmx"; do
  tag="${spec%%:*}"; jmx="${spec#*:}"
  ssh_b "docker stop lab5-flux lab5-jpa lab5-jpa-join >/dev/null 2>&1 || true; docker start lab5-jpa >/dev/null"
  for i in $(seq 1 40); do curl -sf -o /dev/null --max-time 3 "http://$B:8081/actuator/health" && break; sleep 2; done
  rm -f "/tmp/jw_$tag.jtl" "/tmp/jt_$tag.jtl"
  JAVA_HOME="$JM" PATH="$JM/bin:$PATH" "$JMETER" -n -t "$jmx" -Jthreads="$T" -Jramp=5 -Jduration=20 \
    -Jhost="$B" -Jport=8081 -Jcsv="$BASE/product_pairs.csv" -l "/tmp/jw_$tag.jtl" -j "/tmp/jw_$tag.log" >/dev/null 2>&1
  u1=$(ssh_b "id=\$(docker inspect lab5-jpa --format '{{.Id}}'); awk '/usage_usec/{print \$2}' /sys/fs/cgroup/system.slice/docker-\$id.scope/cpu.stat")
  JAVA_HOME="$JM" PATH="$JM/bin:$PATH" "$JMETER" -n -t "$jmx" -Jthreads="$T" -Jramp=5 -Jduration="$D" \
    -Jhost="$B" -Jport=8081 -Jcsv="$BASE/product_pairs.csv" -l "/tmp/jt_$tag.jtl" -j "/tmp/jt_$tag.log" >/dev/null 2>&1
  u2=$(ssh_b "id=\$(docker inspect lab5-jpa --format '{{.Id}}'); awk '/usage_usec/{print \$2}' /sys/fs/cgroup/system.slice/docker-\$id.scope/cpu.stat")
  python3 - "/tmp/jt_$tag.jtl" "$tag" "$D" "$u1" "$u2" <<'PY'
import csv,sys
p,tag,d,u1,u2=sys.argv[1],sys.argv[2],float(sys.argv[3]),int(sys.argv[4]),int(sys.argv[5])
n=0; b=[]; codes={}
with open(p,encoding='utf-8',errors='replace') as f:
    r=csv.reader(f); h=next(r); ib=h.index('bytes'); ic=h.index('responseCode')
    for row in r:
        n+=1; b.append(int(row[ib])); codes[row[ic]]=codes.get(row[ic],0)+1
cpu=(u2-u1)/1e6
print("%-4s samples=%-7d rps=%7.1f bytes_mean=%.0f[min=%d max=%d] cpu=%.1fs cpu_per_req=%.3f ms codes=%s"
      % (tag,n,n/d,sum(b)/len(b),min(b),max(b),cpu,1000*cpu/max(n,1),codes))
PY
done
ssh_b "docker stop lab5-jpa >/dev/null 2>&1 || true"
echo "=== 结束 ==="
