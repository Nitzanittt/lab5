#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JTL 稳态统计（v3，最后一轮整改：严格锁定正式协议）

口径（全流程唯一，与实验手册及 vFinal 指令一致）：
    TOTAL_DURATION = 130 s      JMeter Thread Group duration
    RAMP_UP        = 10 s       JMeter ThreadGroup.ramp_time
    STEADY_DURATION= 120 s      = TOTAL - RAMP，吞吐量分母就是它
    WARMUP         = 45 s（由 run_one.sh 控制，本程序不重复实现）

时间基准：JMeter 日志中的 "Running test (epoch_ms)"，不是 JTL 首样本、也不是 shell 启动时刻。
JTL 的 timeStamp 是样本 START 时间，窗口取左闭右开 [start+ramp, start+total)。

vFinal 第 3.5 / 4.1 节严格协议：
  * 正式运行必须 total=130、ramp=10、steady=120（三者同时检查，不能只检查 total-ramp=120）
  * 冒烟运行允许非标准时长，但必须 ALLOW_NONSTANDARD=1 且 run_id 以 smoke_ 开头；
    输出 protocol_standard=false / nonstandard=true，并记录实际 total/ramp/steady
  * 正式 run_id 下出现非标准参数、或冒烟标记与 run_id 不匹配，一律非 0 退出
  * 输出 protocol_standard / nonstandard / run_id / total_duration_s / ramp_up_s /
    steady_duration_s 字段，供 recompute_final.py 与 final_gate.py 核验
  * 窗口起点 = 日志起点 + ramp，窗口终点 = 日志起点 + total（不用 JTL 首样本或 shell 时刻）

usage:
    stat.py <jtl> <jmeter.log> <ramp_s> <total_s> <out.json>
    ALLOW_NONSTANDARD=1  允许非标准（仅冒烟，且 run_id 必须以 smoke_ 开头）
    RUN_ID=<run_id>      当前批次 id；正式批次禁止非标准参数

出错即退出（非 0），不静默回退，不把缺失值补 0。
"""
import csv
import hashlib
import math
import json
import os
import re
import sys

RUNNING_RE = re.compile(r"Running test \((\d{13})\)")
PCT_METHOD = "nearest-rank：ceil(p*n/100)-1"
COVER_TOL_MS = 2000
FORMAL_TOTAL, FORMAL_RAMP, FORMAL_STEADY = 130.0, 10.0, 120.0


def die(msg, code=2):
    sys.stderr.write("STAT-FAIL: %s\n" % msg)
    sys.exit(code)


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = math.ceil(p / 100.0 * len(sorted_vals)) - 1
    k = max(0, min(len(sorted_vals) - 1, k))
    return sorted_vals[k]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_start_ms(log_path):
    if not os.path.isfile(log_path):
        die("JMeter 日志不存在：%s（不允许回退到 JTL 首样本）" % log_path)
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = RUNNING_RE.search(line)
            if m:
                return int(m.group(1))
    die("日志里没有 'Running test (epoch_ms)'：%s" % log_path)


def protocol(ramp, total, steady):
    """返回 (protocol_standard, nonstandard, 原因)。严格三者同时校验。"""
    standard = (ramp == FORMAL_RAMP and total == FORMAL_TOTAL and steady == FORMAL_STEADY)
    allow = os.environ.get("ALLOW_NONSTANDARD") == "1"
    run_id = os.environ.get("RUN_ID", "")
    smoke = run_id.startswith("smoke_")
    if standard:
        if allow:
            die("ALLOW_NONSTANDARD=1 只允许与冒烟 run_id 及非标准时长同时使用（当前为正式协议）")
        return True, False, ""
    if not allow:
        die("正式运行必须 total=130 ramp=10 steady=120；实测 total=%.0f ramp=%.0f steady=%.0f。"
            "若确为冒烟，须 ALLOW_NONSTANDARD=1 且 run_id 以 smoke_ 开头" % (total, ramp, steady))
    if not smoke:
        die("非标准参数只能用于冒烟（run_id 必须以 smoke_ 开头），当前 run_id=%r；"
            "正式 run_id 下出现非标准参数必须失败" % run_id)
    return False, True, "冒烟非标准：total=%.0f ramp=%.0f steady=%.0f，结果不得进入正式汇总" % (
        total, ramp, steady)


def main():
    if len(sys.argv) != 6:
        die(__doc__)
    jtl, jlog = sys.argv[1], sys.argv[2]
    ramp, total = float(sys.argv[3]), float(sys.argv[4])
    out = sys.argv[5]

    steady = total - ramp
    standard, nonstandard, note = protocol(ramp, total, steady)
    if note:
        print("[SMOKE] " + note)

    if not os.path.isfile(jtl) or os.path.getsize(jtl) == 0:
        die("JTL 不存在或为空：%s" % jtl)

    start_ms = read_start_ms(jlog)
    # 窗口起点/终点严格由日志起点 + ramp / + total 推导，不使用 JTL 首样本、shell 时刻
    win_start = start_ms + int(round(ramp * 1000))
    win_end = start_ms + int(round(total * 1000))
    if win_end - win_start != int(round(steady * 1000)):
        die("窗口长度与 steady 不一致（起点 %d 终点 %d steady %.0f）" % (win_start, win_end, steady))
    if standard and (win_end - win_start != 120000):
        die("正式统计窗口必须是 120000 ms")

    rows = []
    with open(jtl, newline="") as f:
        for r in csv.DictReader(f):
            ts = r.get("timeStamp", "")
            if not ts.isdigit():
                die("JTL 存在非法 timeStamp：%r" % ts)
            rows.append(r)
    if not rows:
        die("JTL 没有样本：%s" % jtl)

    ts_all = [int(r["timeStamp"]) for r in rows]
    first_ts, last_ts = min(ts_all), max(ts_all)
    if first_ts > win_start:
        die("首样本 %d 晚于窗口起点 %d：ramp 内没有采样，窗口不可信" % (first_ts, win_start))
    if last_ts < win_end - COVER_TOL_MS:
        die("末样本 %d 早于窗口终点 %d（差 %.2f s）：窗口未被完整覆盖"
            % (last_ts, win_end, (win_end - last_ts) / 1000.0))

    sel = [r for r in rows if win_start <= int(r["timeStamp"]) < win_end]
    if not sel:
        die("窗口内没有样本")

    lat = sorted(int(r["elapsed"]) for r in sel)
    err = sum(1 for r in sel if r["success"].lower() != "true")
    codes = {}
    for r in sel:
        k = r.get("responseCode", "?")
        codes[k] = codes.get(k, 0) + 1

    res = {
        "jtl": jtl,
        "jmeter_log": jlog,
        "jtl_sha256": sha256(jtl),
        "jmeter_log_sha256": sha256(jlog),
        "run_id": os.environ.get("RUN_ID", ""),
        "protocol_standard": standard,
        "nonstandard": nonstandard,
        "total_duration_s": total,
        "ramp_up_s": ramp,
        "steady_duration_s": steady,
        "test_start_ms": start_ms,
        "samples_total": len(rows),
        "samples_in_window": len(sel),
        "window": {
            "start_ms": win_start,
            "end_ms": win_end,
            "total_duration_s": total,
            "ramp_up_s": ramp,
            "steady_duration_s": steady,
            "test_start_ms": start_ms,
            "start_rule": "Running test (epoch_ms) + ramp_up_s",
            "end_rule": "Running test (epoch_ms) + total_duration_s",
            "first_sample_ms": first_ts,
            "last_sample_ms": last_ts,
            "last_sample_offset_s": round((last_ts - win_start) / 1000.0, 2),
            "interval": "[start,end)；timeStamp 为样本 START 时间",
        },
        "throughput_rps": round(len(sel) / steady, 2),
        "throughput_denominator_s": steady,
        "avg_ms": round(sum(lat) / len(lat), 2),
        "p50_ms": pct(lat, 50),
        "p90_ms": pct(lat, 90),
        "p95_ms": pct(lat, 95),
        "p99_ms": pct(lat, 99),
        "min_ms": lat[0],
        "max_ms": lat[-1],
        "errors": err,
        "error_rate_pct": round(err * 100.0 / len(sel), 3),
        "response_codes": dict(sorted(codes.items())),
        "percentile_method": PCT_METHOD,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("%-28s n=%7d  thr=%8.2f  avg=%7.2f  p95=%5s  p99=%5s  max=%6s  err=%d  protocol=%s"
          % (os.path.basename(jtl), len(sel), res["throughput_rps"], res["avg_ms"],
             res["p95_ms"], res["p99_ms"], res["max_ms"], err,
             "standard" if standard else "NONSTANDARD(smoke)"))


if __name__ == "__main__":
    main()
