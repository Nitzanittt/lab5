#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对照 mon.py 旧口径（Counter 也用 <end 过滤）与新口径（端点法）的差异。

输出 05_结果数据/mon_counter_boundary_check.json，仅作口径修复的验证证据；
原始 *.mon.json 与 summary.csv 均保留不改。
"""
import glob
import json
import os
import sys

COUNTERS = ("app_http_count", "app_gc_pause_sum", "app_http_sum", "db_global_questions")
PAIRS = [
    ("r20261213_2047", "05_结果数据/主实验/r20261213_2047", "05_结果数据/mon_v4/r20261213_2047"),
    ("r_join_2047", "05_结果数据/Join补充实验/r_join_2047", "05_结果数据/mon_v4/r_join_2047"),
]


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        root, "05_结果数据", "mon_counter_boundary_check.json")
    rows = []
    for rid, old_dir, new_dir in PAIRS:
        od, nd = os.path.join(root, old_dir), os.path.join(root, new_dir)
        for op in sorted(glob.glob(os.path.join(od, "*.mon.json"))):
            stem = os.path.basename(op)
            np_ = os.path.join(nd, stem)
            if not os.path.isfile(np_):
                continue
            a, b = json.load(open(op, encoding="utf-8")), json.load(open(np_, encoding="utf-8"))
            rec = {"run_id": rid, "case": stem[:-9], "counters": {}}
            for c in COUNTERS:
                x, y = a["metrics"].get(c, {}), b["metrics"].get(c, {})
                rec["counters"][c] = {
                    "old_delta": x.get("delta"), "new_delta": y.get("delta"),
                    "old_rate_per_s": x.get("rate_per_s"), "new_rate_per_s": y.get("rate_per_s"),
                    "new_coverage_s": (y.get("counter") or {}).get("coverage_s"),
                    "new_boundary_ok": (y.get("counter") or {}).get("boundary_ok"),
                    "delta_diff": (None if x.get("delta") is None or y.get("delta") is None
                                   else round(y["delta"] - x["delta"], 3)),
                }
            hb = b["metrics"].get("host_b_cpu_pct", {})
            rec["host_b_cpu"] = {
                "old_n_points": a["metrics"].get("host_b_cpu_pct", {}).get("n_points"),
                "new_n_points": hb.get("n_points"),
                "new_n_points_per_cpu": hb.get("n_points_per_cpu"),
                "new_n_cpu": hb.get("n_cpu"),
                "boundary": hb.get("boundary"),
                "old_mean": a["metrics"].get("host_b_cpu_pct", {}).get("mean"),
                "new_mean": hb.get("mean"),
            }
            rows.append(rec)
    doc = {
        "note": "mon.py v4 端点法复采（05_结果数据/mon_v4/）与原 *.mon.json 对照；原始文件未改动",
        "old_rule": "Counter 也用 [start,end) 过滤后 vals[-1]-vals[0]，少覆盖 1 个抓取间隔；rate 无条件除以 120",
        "new_rule": "Counter 取 <=start 与 <=end 的相邻端点，rate=delta/实际覆盖秒数；记录起止采样时间与边界检查",
        "total_cases": len(rows),
        "all_new_coverage_120s": all(
            all((r["counters"][c]["new_coverage_s"] == 120.0)
                for c in COUNTERS if r["counters"][c]["new_coverage_s"] is not None)
            for r in rows),
        "all_boundary_ok": all(
            (r["counters"][c]["new_boundary_ok"] is not False) for r in rows for c in COUNTERS),
        "mysql_questions_note": "mysql_global_status_questions 仍是全局近似指标（含事务控制、exporter 与维护语句），"
                                "不得改名为业务 SQL 数量；summary.csv 的限定说明保留",
        "rows": rows,
    }
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("对照 %d 档；新口径全部覆盖 120.0 s = %s；边界检查全通过 = %s" %
          (len(rows), doc["all_new_coverage_120s"], doc["all_boundary_ok"]))
    print("写出", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
