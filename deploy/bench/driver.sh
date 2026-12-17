#!/usr/bin/env bash
# 主实验：五档 × 两版本，严格依次执行（两个版本不同时运行）；任一档失败立即中止。
#
# 协议要点（2026-12-13 修订）：同一版本的 5 个档位复用同一个 JVM（容器只在版本切换时启动），
# 每档前做定长预热。理由与实测证据见 06_文档/07_波动与协议修订.md。
#
#   driver.sh <run_id>
#   WARMUP=45 预处理时长（默认 45 s，与正式批次 meta 一致）
set -Eeuo pipefail
RID="${1:?run_id}"
BASE="${BASE:-/root/bench}"
TIERS="${TIERS:-1 10 50 100 200}"
VERSIONS="${VERSIONS:-jpa flux}"
WARMUP="${WARMUP:-45}"

mkdir -p "$BASE/results/$RID"
echo "run_id=$RID  tiers=[$TIERS]  versions=[$VERSIONS]  warmup=${WARMUP}s  $(date -Iseconds)" \
  | tee "$BASE/results/$RID/driver.log"

for V in $VERSIONS; do
  for T in $TIERS; do
    if ! bash "$BASE/run_one.sh" "$V" "$T" "$RID" 130 10 "$WARMUP" 2>&1 | tee -a "$BASE/results/$RID/driver.log"; then
      echo "=== FAILED at $V/$T，已中止（后续档位不再执行）===" | tee -a "$BASE/results/$RID/driver.log"
      exit 1
    fi
  done
done

echo "=== all done: $BASE/results/$RID ===" | tee -a "$BASE/results/$RID/driver.log"
ls -l "$BASE/results/$RID"
