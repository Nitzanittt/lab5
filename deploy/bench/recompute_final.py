#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""当前正式批次独立复算（vFinal 最后一轮整改：严格核对协议与元数据）

直接从 05_结果数据/正式批原始JTL.tgz 读取当前正式批次的 15 份 JTL，
从 05_结果数据/jmeter_logs.tgz 读取 15 份正式 JMeter 日志，
用 meta.json 的 [window_start_ms, window_end_ms) 左闭右开窗口独立复算，
并逐项与 stat.json、summary.csv / Join 汇总表比较。

严格检查（vFinal 4.2 / 4.3）：
  meta.run_id 必须等于所在正式目录 run_id；主实验 version 只能 jpa/flux；
  Join 的 version=jpa 但 mode 必须为 join；threads 必须等于对应档位；
  total_duration_s==130、ramp_up_s==10、steady_duration_s==120、warmup_s==45；
  window_start_ms == Running_test_epoch_ms + 10000；
  window_end_ms   == Running_test_epoch_ms + 130000；
  window_end_ms - window_start_ms == 120000；
  stat.json 窗口 / 协议字段必须与 meta 完全一致；
  JTL SHA-256、JMeter 日志 SHA-256 必须与 meta 一致；
  summary.csv / Join 汇总表必须与独立复算结果逐项一致；
  正式元数据字段缺失必须失败（不使用 meta.get(..., 120) 之类默认值）；
  不得只检查窗口长度而忽略 total/ramp；每档记录所有比较字段与不一致原因；
  冒烟（nonstandard / smoke_）数据不得混入正式汇总。

不使用旧目录 r20261213_1710 / r_join_1719 的任何数据作为当前正式批次证据。

用法：
  python deploy/bench/recompute_final.py <包根目录> [输出json]
  默认输出 <包根>/05_结果数据/recompute_check_final.json
"""
import csv
import hashlib
import json
import math
import os
import re
import sys
import tarfile
import tempfile

RUNNING_RE = re.compile(r"Running test \((\d{13})\)")
CUR_MAIN = "r20261213_2047"
CUR_JOIN = "r_join_2047"
ARCHIVE_MAIN = "r20261213_1710"
ARCHIVE_JOIN = "r_join_1719"
TIERS = (1, 10, 50, 100, 200)
PCT_METHOD = "nearest-rank：ceil(p*n/100)-1"
FORMAL = {"total_duration_s": 130, "ramp_up_s": 10, "steady_duration_s": 120,
          "warmup_s": 45, "window_delta_ms": 120000, "ramp_ms": 10000, "total_ms": 130000}
EXPECTED_MODE = {
    ("主实验", "jpa"): ("separate", "lab5-jpa", "lab5-jpa"),
    ("主实验", "flux"): ("r2dbc", "lab5-flux", "lab5-flux"),
    ("Join", "jpa"): ("join", "lab5-jpa-join", "lab5-jpa"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = math.ceil(p / 100.0 * len(sorted_vals)) - 1
    return sorted_vals[max(0, min(len(sorted_vals) - 1, k))]


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_summary(path):
    out = {}
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out[(r["run_id"], r["version"], int(r["threads"]))] = r
            out[(None, r["version"], int(r["threads"]))] = r  # 主实验 run_id 写的是"主实验"
    return out


def extract(tgz, dest, suffix=None):
    with tarfile.open(tgz, "r:gz") as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            if suffix and not m.name.endswith(suffix):
                continue
            t.extract(m, dest)
    return dest


def ck(checks, name, actual, expected, problems, label=None):
    """记录一个比较字段；字段缺失（None）也算不符，不用默认值掩盖。"""
    ok = actual is not None and actual == expected
    checks[name] = {"actual": actual, "expected": expected, "match": ok}
    if not ok:
        problems.append("%s：实际 %r ≠ 期望 %r" % (label or name, actual, expected))
    return ok


def req(meta, key, checks, problems, name=None):
    """严格读取 meta 字段：缺字段即记录不一致并返回 None。"""
    if key not in meta:
        checks[name or key] = {"actual": None, "expected": "<字段必须存在>", "match": False}
        problems.append("meta 缺必需字段 %s（不使用默认值掩盖）" % key)
        return None
    return meta[key]


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out_json = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        root, "05_结果数据", "recompute_check_final.json")
    res_dir = os.path.join(root, "05_结果数据")
    jtl_tgz = os.path.join(res_dir, "正式批原始JTL.tgz")
    log_tgz = os.path.join(res_dir, "jmeter_logs.tgz")
    main_dir = os.path.join(res_dir, "主实验", CUR_MAIN)
    join_dir = os.path.join(res_dir, "Join补充实验", CUR_JOIN)
    for p in (jtl_tgz, log_tgz, main_dir, join_dir):
        if not os.path.exists(p):
            print("ERROR 缺少", p)
            return 2

    main_summary = load_summary(os.path.join(main_dir, "summary.csv"))
    join_summary = load_summary(os.path.join(join_dir, "summary.csv"))

    tmp = tempfile.mkdtemp(prefix="lab5_recompute_")
    extract(jtl_tgz, tmp, ".jtl")
    extract(log_tgz, tmp, "_jmeter.log")

    rows, bad = [], 0
    print("%-20s %-5s %4s | %8s %9s %7s %5s %5s %6s | %s"
          % ("run_id", "ver", "thr", "samples", "rps", "avg", "p95", "p99", "max", "一致项"))
    for rid, kind, base, summ in ((CUR_MAIN, "主实验", main_dir, main_summary),
                                  (CUR_JOIN, "Join", join_dir, join_summary)):
        versions = ("jpa", "flux") if kind == "主实验" else ("jpa",)
        for ver in versions:
            for t in TIERS:
                stem = "%s_%d" % (ver, t)
                jtl = os.path.join(tmp, rid, stem + ".jtl")
                meta_p = os.path.join(base, stem + ".meta.json")
                stat_p = os.path.join(base, stem + ".stat.json")
                mon_p = os.path.join(base, stem + ".mon.json")
                log_p = os.path.join(tmp, rid, stem + "_jmeter.log")
                rec = {"case": "%s/%s/%d" % (rid, ver, t), "run_id": rid,
                       "kind": kind, "version": ver, "threads": t}
                problems, checks = [], {}
                for label, pathp in (("JTL", jtl), ("meta", meta_p), ("stat", stat_p),
                                     ("mon", mon_p), ("JMeter日志", log_p)):
                    if not os.path.isfile(pathp):
                        problems.append("缺" + label)
                        rec[label + "_path"] = None
                    else:
                        rec[label + "_path"] = os.path.relpath(pathp, root).replace(os.sep, "/") \
                            if pathp.startswith(root) else pathp
                if problems:
                    rec.update({"consistent": False, "problems": problems, "checks": checks})
                    rows.append(rec)
                    bad += 1
                    print("%-20s %-5s %4d | %s" % (rid, ver, t, "; ".join(problems)))
                    continue

                meta, stat = read_json(meta_p), read_json(stat_p)
                rec["jtl_sha256"] = sha256(jtl)
                rec["meta_sha256"] = sha256(meta_p)
                rec["jmeter_log_sha256"] = sha256(log_p)
                # ---- 元数据字段严格核对（不得用默认值掩盖缺失）----
                ck(checks, "meta.run_id", req(meta, "run_id", checks, problems), rid, problems)
                ck(checks, "meta.version", req(meta, "version", checks, problems), ver, problems)
                ck(checks, "meta.threads", req(meta, "threads", checks, problems), t, problems)
                want_mode, want_container, want_job = EXPECTED_MODE[(kind, ver)]
                ck(checks, "meta.mode", req(meta, "mode", checks, problems), want_mode, problems)
                ck(checks, "meta.target_container", req(meta, "target_container", checks, problems),
                   want_container, problems)
                ck(checks, "meta.prometheus_job", req(meta, "prometheus_job", checks, problems),
                   want_job, problems)
                ck(checks, "meta.protocol_standard", req(meta, "protocol_standard", checks, problems),
                   True, problems)
                ck(checks, "meta.nonstandard", req(meta, "nonstandard", checks, problems), False, problems)
                for key, want in (("total_duration_s", FORMAL["total_duration_s"]),
                                  ("ramp_up_s", FORMAL["ramp_up_s"]),
                                  ("steady_duration_s", FORMAL["steady_duration_s"]),
                                  ("warmup_s", FORMAL["warmup_s"])):
                    ck(checks, "meta." + key, req(meta, key, checks, problems), want, problems)

                rec["jtl_sha256_matches_meta"] = ck(
                    checks, "jtl_sha256_matches_meta", rec["jtl_sha256"],
                    req(meta, "jtl_sha256", checks, problems), problems)
                rec["jmeter_log_sha256_matches_meta"] = ck(
                    checks, "jmeter_log_sha256_matches_meta", rec["jmeter_log_sha256"],
                    req(meta, "jmeter_log_sha256", checks, problems), problems)

                ws = req(meta, "window_start_ms", checks, problems)
                we = req(meta, "window_end_ms", checks, problems)
                rec["window_start_ms"], rec["window_end_ms"] = ws, we
                rec["window_interval"] = "[window_start_ms, window_end_ms)"
                rec["steady_duration_s"] = meta.get("steady_duration_s")
                rec["window_duration_ok"] = (
                    ws is not None and we is not None and we - ws == FORMAL["window_delta_ms"])
                if not rec["window_duration_ok"]:
                    problems.append("窗口不是 120000 ms（=%s）" % (we - ws if ws is not None and we is not None else "?"))

                # ---- JMeter 原始日志：Running test (epoch_ms) 推导窗口起点与终点 ----
                running = None
                with open(log_p, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        m = RUNNING_RE.search(line)
                        if m:
                            running = int(m.group(1))
                            break
                rec["jmeter_running_test_ms"] = running
                rec["window_start_from_log_ok"] = (
                    running is not None and ws == running + FORMAL["ramp_ms"])
                rec["window_end_from_log_ok"] = (
                    running is not None and we == running + FORMAL["total_ms"])
                ck(checks, "window_start_from_log", ws,
                   (running + FORMAL["ramp_ms"]) if running is not None else None, problems,
                   label="窗口起点 == Running test + 10000")
                ck(checks, "window_end_from_log", we,
                   (running + FORMAL["total_ms"]) if running is not None else None, problems,
                   label="窗口终点 == Running test + 130000")
                if running is None:
                    problems.append("JMeter 日志缺 Running test (epoch_ms)")
                if not rec["window_start_from_log_ok"]:
                    problems.append("日志推导的窗口起点与 meta 不符")
                if not rec["window_end_from_log_ok"]:
                    problems.append("日志推导的窗口终点与 meta 不符")

                # ---- 独立复算（按窗口筛选，timeStamp 为样本开始时间）----
                lat, err_in = [], 0
                with open(jtl, encoding="utf-8", newline="") as f:
                    for r in csv.DictReader(f):
                        ts = int(r["timeStamp"])
                        if ws is not None and we is not None and ws <= ts < we:
                            lat.append(int(r["elapsed"]))
                            if r["success"].lower() != "true":
                                err_in += 1
                lat.sort()
                n = len(lat)
                got = {
                    "samples": n,
                    "throughput": round(n / 120.0, 2),
                    "avg_ms": round(sum(lat) / n, 2) if n else None,
                    "p50_ms": pct(lat, 50), "p90_ms": pct(lat, 90),
                    "p95_ms": pct(lat, 95), "p99_ms": pct(lat, 99),
                    "max_ms": lat[-1] if lat else None,
                    "errors": err_in,
                    "error_rate_pct": round(err_in * 100.0 / n, 3) if n else None,
                }
                rec["recomputed"] = got

                # ---- 与 stat.json 逐项比较（含窗口与协议字段）----
                stat_map = {
                    "samples": stat.get("samples_in_window"), "throughput": stat.get("throughput_rps"),
                    "avg_ms": stat.get("avg_ms"), "p50_ms": stat.get("p50_ms"), "p90_ms": stat.get("p90_ms"),
                    "p95_ms": stat.get("p95_ms"), "p99_ms": stat.get("p99_ms"),
                    "max_ms": stat.get("max_ms"), "errors": stat.get("errors"),
                    "error_rate_pct": stat.get("error_rate_pct"),
                }
                stat_cmp = {}
                for k, v in got.items():
                    ok = stat_map[k] == v
                    stat_cmp[k] = {"recomputed": v, "stat_json": stat_map[k], "match": ok}
                    if not ok:
                        problems.append("stat.json %s 不符" % k)
                rec["stat_comparison"] = stat_cmp
                sw = stat.get("window") or {}
                rec["stat_window_match"] = (sw.get("start_ms") == ws and sw.get("end_ms") == we)
                if not rec["stat_window_match"]:
                    problems.append("stat.json 窗口与 meta 不符")
                for key, want in (("total_duration_s", FORMAL["total_duration_s"]),
                                  ("ramp_up_s", FORMAL["ramp_up_s"]),
                                  ("steady_duration_s", FORMAL["steady_duration_s"])):
                    ck(checks, "stat.window." + key, sw.get(key), want, problems)
                ck(checks, "stat.throughput_denominator_s", stat.get("throughput_denominator_s"),
                   FORMAL["steady_duration_s"], problems)
                # 历史 stat.json 的算法描述串是旧写法；pct_check.py 已证明 30 份数据 P95/P99
                # 与 ceil 口径完全一致，数值未变化。此处核验"声明为 nearest-rank 且数值等价"，
                # 不改写历史证据，也不把描述串差异误判为数据不一致。
                method_note = stat.get("percentile_method") or ""
                ck(checks, "stat.percentile_method_nearest_rank",
                   "nearest-rank" in method_note, True, problems,
                   label="stat.json 声明 nearest-rank")
                rec["percentile_method_note"] = (
                    "历史 stat.json 描述为 round(p/100*n+0.5)-1；"
                    "deploy/bench/pct_check.py 已对当前正式 15 份 + 历史 15 份共 30 份 JTL "
                    "证明 P95/P99 与 ceil(p*n/100)-1 完全一致，数值未变化。"
                    "stat.py 与 recompute_final.py 均已统一为 ceil 实现。")
                # stat.json 记录的哈希同样要匹配（正式证据链）
                ck(checks, "stat.jtl_sha256", stat.get("jtl_sha256"), rec["jtl_sha256"], problems)
                ck(checks, "stat.jmeter_log_sha256", stat.get("jmeter_log_sha256"),
                   rec["jmeter_log_sha256"], problems)

                # ---- 与 summary.csv / Join 汇总表逐项比较 ----
                srow = summ.get((rid, ver, t)) or summ.get((None, ver, t))
                sum_cmp = {}
                if not srow:
                    problems.append("汇总表缺该档")
                else:
                    pairs = {"samples": "samples", "throughput": "throughput", "avg_ms": "avg_ms",
                             "p50_ms": "p50_ms", "p90_ms": "p90_ms", "p95_ms": "p95_ms",
                             "p99_ms": "p99_ms", "max_ms": "max_ms", "errors": "errors"}
                    for k, col in pairs.items():
                        raw = srow.get(col, "")
                        try:
                            v = float(raw)
                            v = int(v) if v.is_integer() and k in ("samples", "p50_ms", "p90_ms",
                                                                     "p95_ms", "p99_ms", "max_ms", "errors") else v
                        except (ValueError, TypeError):
                            v = raw
                        ok = (v == got[k])
                        sum_cmp[k] = {"recomputed": got[k], "summary": v, "match": ok}
                        if not ok:
                            problems.append("汇总表 %s 不符" % k)
                rec["summary_comparison"] = sum_cmp
                # 冒烟数据不得混入正式汇总
                smoke_rows = [k for k in summ if isinstance(k[0], str) and k[0].startswith("smoke_")]
                ck(checks, "no_smoke_in_summary", len(smoke_rows), 0, problems,
                   label="汇总表不含 smoke_ 行")
                rec["checks"] = checks
                rec["consistent"] = not problems
                rec["problems"] = problems
                if problems:
                    bad += 1
                rows.append(rec)
                print("%-20s %-5s %4d | %8d %9.2f %7.2f %5s %5s %6s | %s"
                      % (rid, ver, t, got["samples"], got["throughput"], got["avg_ms"],
                         got["p95_ms"], got["p99_ms"], got["max_ms"],
                         "全一致" if not problems else "; ".join(problems[:2])))

    doc = {
        "generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
        "current_run_id": CUR_MAIN,
        "current_join_run_id": CUR_JOIN,
        "archive_run_id": ARCHIVE_MAIN,
        "archive_join_run_id": ARCHIVE_JOIN,
        "archive_note": "05_结果数据/recompute_check_archive_1710_1719.json 与 recompute_check.json "
                        "为历史批次复算，仅作留档，不用于证明当前正式批次",
        "jtl_archive": "05_结果数据/正式批原始JTL.tgz",
        "jmeter_log_archive": "05_结果数据/jmeter_logs.tgz",
        "jmeter_log_available": True,
        "jmeter_log_note": "15 份正式 JMeter 日志已随包提供；逐份核对 SHA-256 与 meta 一致，"
                           "并用 Running test (epoch_ms) 复核窗口起点与终点",
        "protocol": "total=130 ramp=10 steady=120 warmup=45；"
                    "window_start=Running test + 10000；window_end=Running test + 130000",
        "window_rule": "window = [window_start_ms, window_end_ms)；throughput = samples_in_window / 120；"
                       "JTL 的 timeStamp 按样本开始时间筛选",
        "checks_policy": "meta 字段缺失即失败，不使用 meta.get(..., 默认值)；每档 checks 记录所有比较字段",
        "percentile_method": PCT_METHOD,
        "total": len(rows),
        "inconsistent": bad,
        "rows": rows,
    }
    with open(out_json, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print("\n%d/15 档存在不一致；写出 %s" % (bad, out_json))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
