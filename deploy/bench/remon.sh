#!/usr/bin/env bash
# ============================================================================
# 用 mon.py(v4：Counter 端点法 + CPU 一致边界) 按每个档位 meta.json 里记录的窗口重采监控指标
#
#   remon.sh <run_dir> [prom]
#
# 适用场景：统计/监控口径修订后，对**已完成的压测批次**重新取数。
# Prometheus 保留期内的历史区间可重查，窗口起点取自 *_meta.json（= JTL 统计窗口），
# 因此重采结果与 JTL 窗口严格一致，不需要重跑压测。
#
# 注意：job 标签固定为 lab5-jpa / lab5-flux；join 补充实验的容器仍映射到 8081，
#       被同一个 job 抓取，所以按 version 字段映射即可。
# ============================================================================
set -Eeuo pipefail
RUN_DIR="${1:?run_dir}"
PROM="${2:-http://172.31.6.72:19090}"
BASE="${BASE:-/root/bench}"

[ -d "$RUN_DIR" ] || { echo "目录不存在：$RUN_DIR" >&2; exit 2; }

n=0
for meta in "$RUN_DIR"/*.meta.json; do
  [ -e "$meta" ] || { echo "没有 meta.json" >&2; exit 3; }
  base="${meta%.meta.json}"
  read -r ver ws we < <(python3 - "$meta" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
print(d["version"], d["window_start_ms"], d["window_end_ms"])
PY
)
  job="lab5-$ver"
  printf '[%s] %s job=%s window=[%s,%s) ' "$(date +%H:%M:%S)" "$(basename "$base")" "$job" "$ws" "$we"
  python3 "$BASE/mon.py" "$job" "$ws" "$we" "$base.mon.json" "$PROM" || { echo "!! 监控重采失败"; exit 4; }
  n=$((n+1))
done
echo "=== 重采完成：$n 档 ==="
