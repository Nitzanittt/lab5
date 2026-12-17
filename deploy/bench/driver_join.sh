#!/usr/bin/env bash
# 补充实验：join 模式 JPA 的五档压测（严格依次运行，口径与主实验完全一致）。
#   driver_join.sh <run_id>
set -Eeuo pipefail
RID="${1:?run_id}"
BASE="${BASE:-/root/bench}"
TIERS="${TIERS:-1 10 50 100 200}"
WARMUP="${WARMUP:-45}"
mkdir -p "$BASE/results/$RID"
echo "run_id=$RID  mode=join  warmup=${WARMUP}s  tiers=[$TIERS]  $(date -Iseconds)" | tee "$BASE/results/$RID/driver.log"
for T in $TIERS; do
  if ! TARGET_CONTAINER=lab5-jpa-join bash "$BASE/run_one.sh" jpa "$T" "$RID" 130 10 "$WARMUP" 2>&1 \
       | tee -a "$BASE/results/$RID/driver.log"; then
    echo "=== FAILED at join/$T，已中止 ===" | tee -a "$BASE/results/$RID/driver.log"
    exit 1
  fi
done
echo "=== join sweep done: $BASE/results/$RID ===" | tee -a "$BASE/results/$RID/driver.log"
