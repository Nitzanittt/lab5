#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对历史批次（r20261213_1710 / r_join_1719）15 份 JTL 跑 stat.py 并与参考值逐项比对。

注意：这是历史批次复算，输出 recompute_check_archive_1710_1719.json；
当前正式批次请用 recompute_final.py（输出 recompute_check_final.json）。

用法：python recompute.py <raw_jtl根目录> <输出目录> [参考值json]
输出：每档一行的对比表 + 复算目录下 *.stat.json + 差异清单
"""
import json
import os
import subprocess
import sys

REF = {
    ("r20261213_1710", "jpa", 1):   dict(n=50361,  thr=419.7,  avg=2.4,  p95=3,   p99=4,   mx=28),
    ("r20261213_1710", "jpa", 10):  dict(n=184991, thr=1541.6, avg=6.4,  p95=10,  p99=15,  mx=40),
    ("r20261213_1710", "jpa", 50):  dict(n=200119, thr=1667.7, avg=29.9, p95=59,  p99=81,  mx=173),
    ("r20261213_1710", "jpa", 100): dict(n=200144, thr=1667.9, avg=59.9, p95=163, p99=252, mx=618),
    ("r20261213_1710", "jpa", 200): dict(n=194965, thr=1624.7, avg=123.0,p95=423, p99=697, mx=1874),
    ("r20261213_1710", "flux", 1):  dict(n=46864,  thr=390.5,  avg=2.5,  p95=3,   p99=4,   mx=31),
    ("r20261213_1710", "flux", 10): dict(n=160628, thr=1338.6, avg=7.4,  p95=12,  p99=18,  mx=46),
    ("r20261213_1710", "flux", 50): dict(n=167612, thr=1396.8, avg=35.8, p95=51,  p99=60,  mx=99),
    ("r20261213_1710", "flux", 100):dict(n=165537, thr=1379.5, avg=72.4, p95=89,  p99=99,  mx=143),
    ("r20261213_1710", "flux", 200):dict(n=164988, thr=1374.9, avg=145.4,p95=163, p99=175, mx=221),
    ("r_join_1719", "jpa", 1):      dict(n=61730,  thr=514.4,  avg=1.9,  p95=2,   p99=3,   mx=31),
    ("r_join_1719", "jpa", 10):     dict(n=227422, thr=1895.2, avg=5.2,  p95=8,   p99=13,  mx=41),
    ("r_join_1719", "jpa", 50):     dict(n=257955, thr=2149.6, avg=23.2, p95=48,  p99=68,  mx=178),
    ("r_join_1719", "jpa", 100):    dict(n=248224, thr=2068.5, avg=48.3, p95=139, p99=218, mx=706),
    ("r_join_1719", "jpa", 200):    dict(n=247277, thr=2060.6, avg=97.0, p95=327, p99=512, mx=1420),
}


def main():
    raw, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    stat = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stat.py")
    bad = 0
    results = []
    print("%-16s %-5s %4s | %9s %8s %7s %5s %5s %6s | %s"
          % ("run", "ver", "thr", "samples", "rps", "avg", "p95", "p99", "max", "vs 参考值"))
    for (rid, ver, thr), ref in sorted(REF.items()):
        jtl = os.path.join(raw, rid, "%s_%d.jtl" % (ver, thr))
        jlog = os.path.join(raw, rid, "%s_%d_jmeter.log" % (ver, thr))
        out = os.path.join(outdir, rid, "%s_%d.stat.json" % (ver, thr))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        p = subprocess.run([sys.executable, stat, jtl, jlog, "10", "130", out],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print("FAIL %s/%s/%d: %s" % (rid, ver, thr, p.stderr.strip()))
            results.append({"run_id": rid, "version": ver, "threads": thr,
                            "error": p.stderr.strip()[:200]})
            bad += 1
            continue
        d = json.load(open(out, encoding="utf-8"))
        got = dict(n=d["samples_in_window"], thr=d["throughput_rps"], avg=d["avg_ms"],
                   p95=d["p95_ms"], p99=d["p99_ms"], mx=d["max_ms"])
        diffs = []
        for k in ("n", "thr", "avg", "p95", "p99", "mx"):
            if abs(got[k] - ref[k]) > 0.051:
                diffs.append("%s %s≠%s" % (k, got[k], ref[k]))
        print("%-16s %-5s %4d | %9d %8.1f %7.2f %5s %5s %6s | %s"
              % (rid, ver, thr, got["n"], got["thr"], got["avg"],
                 got["p95"], got["p99"], got["mx"], "一致" if not diffs else " / ".join(diffs)))
        results.append({"run_id": rid, "version": ver, "threads": thr,
                        "samples": got["n"], "throughput": got["thr"],
                        "reference_throughput": ref["thr"],
                        "avg_ms": got["avg"], "p99_ms": got["p99"],
                        "consistent": not diffs, "diff": " / ".join(diffs)})
        if diffs:
            bad += 1
    print("\n%d/15 档与参考值不一致" % bad)
    summary = {"total": len(results), "inconsistent": bad,
               "batch_kind": "历史批次复算（留档）",
               "run_ids": ["r20261213_1710", "r_join_1719"],
               "note": "当前正式批次 r20261213_2047 / r_join_2047 的独立复算见 recompute_final.py 与 recompute_check_final.json",
               "window": "[start+10s, start+130s)，分母 120 s",
               "tolerance": 0.051, "rows": results}
    with open(os.path.join(outdir, "..", "recompute_check_archive_1710_1719.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
