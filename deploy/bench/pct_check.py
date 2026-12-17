#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""百分位算法由 round(p/100*n+0.5)-1 改为 nearest-rank ceil(p*n/100)-1 的影响核验。

对当前正式批次 15 份（正式批原始JTL.tgz）与历史批次 15 份（raw_jtl/）分别计算
P95/P99，比较新旧算法并与对应 stat.json 的值核对；结果写入
05_结果数据/percentile_algorithm_check.json。
"""
import csv
import json
import math
import os
import re
import sys
import tarfile
import tempfile

RUNNING_RE = re.compile(r"Running test \((\d{13})\)")


def old_pct(v, p):
    return v[max(0, min(len(v) - 1, int(round(p / 100.0 * len(v) + 0.5)) - 1))]


def new_pct(v, p):
    return v[max(0, min(len(v) - 1, math.ceil(p / 100.0 * len(v)) - 1))]


def latencies(jtl, log):
    """按 JMeter 日志起点 + 10 s ramp 取 [start+10s, start+130s) 共 120 s 稳态窗口。"""
    start = None
    with open(log, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = RUNNING_RE.search(line)
            if m:
                start = int(m.group(1))
                break
    if start is None:
        return []
    ws, we = start + 10000, start + 130000
    out = []
    with open(jtl, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            ts = int(r["timeStamp"])
            if ws <= ts < we:
                out.append(int(r["elapsed"]))
    return sorted(out)


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        root, "05_结果数据", "percentile_algorithm_check.json")
    res = os.path.join(root, "05_结果数据")
    rows = []

    # 当前正式批次：从 tgz 直接读，日志从 jmeter_logs.tgz
    tmp = tempfile.mkdtemp(prefix="lab5_pct_")
    for tgz, suf in (("正式批原始JTL.tgz", ".jtl"), ("jmeter_logs.tgz", "_jmeter.log")):
        with tarfile.open(os.path.join(res, tgz), "r:gz") as t:
            for m in t.getmembers():
                if m.isfile() and m.name.endswith(suf):
                    t.extract(m, tmp)
    cur_map = {
        "r20261213_2047": os.path.join(res, "主实验", "r20261213_2047"),
        "r_join_2047": os.path.join(res, "Join补充实验", "r_join_2047"),
    }
    for rid, base in cur_map.items():
        for fn in sorted(os.listdir(os.path.join(tmp, rid))):
            if not fn.endswith(".jtl"):
                continue
            stem = fn[:-4]
            jtl = os.path.join(tmp, rid, fn)
            log = os.path.join(tmp, rid, stem + "_jmeter.log")
            st = os.path.join(base, stem + ".stat.json")
            if not (os.path.isfile(log) and os.path.isfile(st)):
                continue
            v = latencies(jtl, log)
            d = json.load(open(st, encoding="utf-8"))
            rec = {"batch": "当前正式批次", "run_id": rid, "case": stem, "n": len(v)}
            for p, key in ((95, "p95_ms"), (99, "p99_ms")):
                rec[key] = {"old_round": old_pct(v, p), "new_ceil": new_pct(v, p),
                            "stat_json": d.get(key),
                            "changed": old_pct(v, p) != new_pct(v, p),
                            "stat_matches_new": new_pct(v, p) == d.get(key)}
            rows.append(rec)

    # 历史批次：raw_jtl/ 目录
    raw = os.path.join(res, "raw_jtl")
    for rid in ("r20261213_1710", "r_join_1719"):
        base = os.path.join(raw, rid)
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(".jtl"):
                continue
            stem = fn[:-4]
            jtl, log, st = (os.path.join(base, fn), os.path.join(base, stem + "_jmeter.log"),
                            os.path.join(base, stem + ".stat.json"))
            if not (os.path.isfile(log) and os.path.isfile(st)):
                continue
            v = latencies(jtl, log)
            d = json.load(open(st, encoding="utf-8"))
            rec = {"batch": "历史批次", "run_id": rid, "case": stem, "n": len(v)}
            for p, key in ((95, "p95_ms"), (99, "p99_ms")):
                rec[key] = {"old_round": old_pct(v, p), "new_ceil": new_pct(v, p),
                            "stat_json": d.get(key),
                            "changed": old_pct(v, p) != new_pct(v, p),
                            "stat_matches_new": new_pct(v, p) == d.get(key)}
            rows.append(rec)

    changed = [r for r in rows if r["p95_ms"]["changed"] or r["p99_ms"]["changed"]]
    mismatch = [r for r in rows if not r["p95_ms"]["stat_matches_new"] or not r["p99_ms"]["stat_matches_new"]]
    doc = {
        "old_method": "k = int(round(p/100*n+0.5)) - 1",
        "new_method": "nearest-rank：ceil(p*n/100)-1",
        "total_cases": len(rows),
        "changed_cases": len(changed),
        "stat_mismatch_cases": len(mismatch),
        "conclusion": ("新旧算法在这 %d 份数据的 P95/P99 上完全一致，且与 stat.json 一致；"
                       "无需更新 summary/图表/报告" % len(rows)) if not changed and not mismatch
                      else "存在差异，需更新 summary/图表/报告",
        "rows": rows,
    }
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("核验 %d 份：算法变化 %d 份，与 stat.json 不符 %d 份" % (len(rows), len(changed), len(mismatch)))
    print(doc["conclusion"])
    print("写出", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
