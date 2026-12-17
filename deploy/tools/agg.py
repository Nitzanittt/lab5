#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总整改后的压测结果（v2）

输入：<run_dir>/*.stat.json（新口径）、*.mon.json（新口径）、*.meta.json
输出：<run_dir>/summary.csv、summary.md

原则：
  * 所有数值只来自原始文件，不硬编码
  * 监控缺失保留空值（None），不写 0，也不参与均值
  * 吞吐差按 (JPA / Flux - 1) * 100% 计算
"""
import csv
import glob
import json
import os
import sys

VERS = ("jpa", "flux")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pick(d, *keys, default=None):
    cur = d
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def one(stat_path):
    st = load(stat_path)
    base = stat_path[: -len(".stat.json")]
    mon_path = base + ".mon.json"
    meta_path = base + ".meta.json"
    mon = load(mon_path) if os.path.isfile(mon_path) else {}
    meta = load(meta_path) if os.path.isfile(meta_path) else {}
    m = mon.get("metrics", {})

    def g(name, key="mean"):
        return pick(m, name, key)

    http_delta = g("app_http_count", "delta")
    db_delta = g("db_global_questions", "delta")
    row = {
        "run_id": os.path.basename(os.path.dirname(stat_path)),
        "version": meta.get("version") or os.path.basename(stat_path).split("_")[0],
        "threads": int(meta.get("threads") or os.path.basename(base).split("_")[1]),
        "samples": st["samples_in_window"],
        "throughput": st["throughput_rps"],
        "avg_ms": st["avg_ms"],
        "p50_ms": st["p50_ms"],
        "p90_ms": st["p90_ms"],
        "p95_ms": st["p95_ms"],
        "p99_ms": st["p99_ms"],
        "max_ms": st["max_ms"],
        "errors": st["errors"],
        "error_rate_pct": st["error_rate_pct"],
        "steady_s": st["window"]["steady_duration_s"],
        "total_s": st["window"]["total_duration_s"],
        "ramp_s": st["window"]["ramp_up_s"],
        "jmeter_java": meta.get("jmeter_java_version"),
        # 应用侧
        # process_cpu_usage 的单位是「占整机 CPU 容量的比例」，0..1，不是核数；
        # 核数口径由 mon.py 派生的 app_cpu_cores = frac × nproc 给出。
        "app_cpu_mean": g("app_cpu_frac"),
        "app_cpu_max": g("app_cpu_frac", "max"),
        "app_cpu_cores_mean": g("app_cpu_cores"),
        "heap_mib_mean": g("app_heap_mib"),
        "heap_mib_max": g("app_heap_mib", "max"),
        "jvm_threads_mean": g("app_threads"),
        "jvm_threads_max": g("app_threads", "max"),
        "http_count_delta": http_delta,
        "http_rps": round(http_delta / st["window"]["steady_duration_s"], 2) if http_delta else None,
        # 主机/数据库
        "host_b_cpu_pct": g("host_b_cpu_pct"),
        "host_c_cpu_pct": g("host_c_cpu_pct"),
        "host_a_cpu_pct": g("host_a_cpu_pct"),
        "host_b_load1": g("host_b_load1"),
        "db_up": g("db_up"),
        "db_questions_delta": db_delta,
        "db_qps_global": round(db_delta / st["window"]["steady_duration_s"], 1) if db_delta else None,
        "db_statements_per_request_global": round(db_delta / http_delta, 2) if (db_delta and http_delta) else None,
        "mon_missing": ",".join(mon.get("missing_required", [])) or "",
        "mon_present": bool(mon),
    }
    return row


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    run_dir = sys.argv[1]
    stats = sorted(glob.glob(os.path.join(run_dir, "*.stat.json")))
    if not stats:
        print("没有找到 stat.json：%s" % run_dir)
        return 1
    rows = [one(p) for p in stats]
    rows.sort(key=lambda r: (r["version"], r["threads"]))

    cols = list(rows[0].keys())
    with open(os.path.join(run_dir, "summary.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    idx = {(r["version"], r["threads"]): r for r in rows}
    tiers = sorted({r["threads"] for r in rows})
    md = ["# 汇总（run_id=%s）" % os.path.basename(run_dir), "",
          "统计口径：总时长 130 s、Ramp-up 10 s、稳态 120 s，吞吐量分母 120 s；窗口取 "
          "[JMeter Running test + 10s, + 130s)。", "",
          "| 并发 | JPA 吞吐 | WebFlux 吞吐 | JPA 领先 | JPA P99 | Flux P99 | JPA 平均 | Flux 平均 |",
          "|---|---|---|---|---|---|---|---|"]
    for t in tiers:
        a, b = idx.get(("jpa", t)), idx.get(("flux", t))
        if not a or not b:
            continue
        lead = (a["throughput"] / b["throughput"] - 1) * 100
        md.append("| %d | %.1f | %.1f | %+.1f%% | %s | %s | %.1f | %.1f |"
                  % (t, a["throughput"], b["throughput"], lead,
                     a["p99_ms"], b["p99_ms"], a["avg_ms"], b["avg_ms"]))

    md += ["", "| 并发 | 版本 | 样本数 | 应用CPU(占整机比例) | 应用CPU(核) | 堆均值(MiB) | JVM活动线程 | B机CPU% | C机CPU% | 全局语句/请求 |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append("| %d | %s | %d | %s | %s | %s | %s | %s | %s | %s |"
                  % (r["threads"], r["version"], r["samples"],
                     "%.3f" % r["app_cpu_mean"] if r["app_cpu_mean"] is not None else "-",
                     "%.2f" % r["app_cpu_cores_mean"] if r.get("app_cpu_cores_mean") is not None else "-",
                     "%.1f" % r["heap_mib_mean"] if r["heap_mib_mean"] is not None else "-",
                     "%.1f" % r["jvm_threads_mean"] if r["jvm_threads_mean"] is not None else "-",
                     "%.1f" % r["host_b_cpu_pct"] if r["host_b_cpu_pct"] is not None else "-",
                     "%.1f" % r["host_c_cpu_pct"] if r["host_c_cpu_pct"] is not None else "-",
                     "%.2f" % r["db_statements_per_request_global"] if r["db_statements_per_request_global"] else "-"))
    md += ["", "> `全局语句/请求` = MySQL 全局 Questions 增量 ÷ 应用 HTTP 请求数，"
               "包含应用事务控制语句与 mysqld_exporter 自身查询，**不能当作业务 SELECT 条数**；"
               "业务 SELECT 条数以 general_log 实测为准（见 06_文档/SQL证据.md）。", ""]
    with open(os.path.join(run_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print("written %s/summary.csv, summary.md（%d 档）" % (run_dir, len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
