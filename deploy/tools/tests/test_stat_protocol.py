#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统计协议模拟测试（vFinal 16.3），10 个场景，真实调用 stat.py / recompute_final.py 函数。

  - 130/10/120 通过；140/20/120 与 130/20/110 正式模式失败
  - 40/10/30 无 ALLOW_NONSTANDARD 失败；带 ALLOW_NONSTANDARD=1 + smoke_ run_id 允许并标记非标准
  - 非标准放入正式 run_id 失败；窗口起点/终点与日志不符失败
  - JTL / JMeter 日志哈希不符、meta 字段缺失由 recompute_final.py 的严格检查判定失败

输出 05_结果数据/模拟测试/stat_protocol_sim_results.json 与每场景文本记录。
用法：python3 deploy/tools/tests/test_stat_protocol.py <包根>
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
STAT = os.path.join(ROOT, "deploy", "bench", "stat.py")
RECOMP = os.path.join(ROOT, "deploy", "bench", "recompute_final.py")
OUTDIR = os.path.join(ROOT, "05_结果数据", "模拟测试")
TMP = tempfile.mkdtemp(prefix="lab5_stat_sim_")
START = 1797165529403


def load(path, name):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def make_data(tag, jtl_start, log_start, ramp, total, tail_cut_ms=0):
    # JTL 样本窗口按 jtl_start 生成；日志 Running test 用 log_start，
    # 两者不同即模拟"窗口起点/终点与日志不符"
    ws, we = jtl_start + ramp * 1000, jtl_start + total * 1000
    jtl = os.path.join(TMP, tag + ".jtl")
    log = os.path.join(TMP, tag + "_jmeter.log")
    with open(jtl, "w", encoding="utf-8", newline="") as f:
        f.write("timeStamp,elapsed,label,responseCode,success,bytes,threads\n")
        ts = ws
        while ts < we - tail_cut_ms:
            f.write("%d,%d,GET /products/1550,200,true,1024,%d\n" % (ts, (ts // 10) % 10 + 1, 1))
            ts += 10
    with open(log, "w", encoding="utf-8") as f:
        f.write("2026-12-13 20:47:00 INFO o.a.j.JMeter: Running test (%d)\n" % log_start)
        f.write("java.version=17.0.13\n")
    return jtl, log


def run_stat(name, ramp, total, allow=False, run_id="r20261213_2047",
             log_shift_ms=0, tail_cut_ms=0, expect_ok=True):
    tag = re.sub(r"[^A-Za-z0-9_]", "_", name)[:28]
    jtl, log = make_data(tag, START, START + log_shift_ms, ramp, total, tail_cut_ms)
    out = os.path.join(TMP, tag + ".stat.json")
    env = dict(os.environ)
    env["RUN_ID"] = run_id
    env["ALLOW_NONSTANDARD"] = "1" if allow else "0"
    cmd = [sys.executable, STAT, jtl, log, str(ramp), str(total), out]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=120)
    text = "$ RUN_ID=%s ALLOW_NONSTANDARD=%s python3 stat.py <jtl> <log> %s %s <out>\n" % (
        run_id, env["ALLOW_NONSTANDARD"], ramp, total)
    text += "# 退出码：%d\n%s%s\n" % (r.returncode, r.stdout, r.stderr)
    extra = ""
    if os.path.isfile(out):
        d = json.load(open(out, encoding="utf-8"))
        extra = ("protocol_standard=%s nonstandard=%s total=%s ramp=%s steady=%s "
                 "window=[%s,%s)\n" % (d["protocol_standard"], d["nonstandard"],
                                       d["total_duration_s"], d["ramp_up_s"],
                                       d["steady_duration_s"], d["window"]["start_ms"],
                                       d["window"]["end_ms"]))
        text += extra
    ok = (r.returncode == 0) == expect_ok
    if ok and os.path.isfile(out):
        d = json.load(open(out, encoding="utf-8"))
        if expect_ok and ramp == 10 and total == 130:
            ok = d["protocol_standard"] is True and d["nonstandard"] is False
        if expect_ok and allow:
            ok = d["protocol_standard"] is False and d["nonstandard"] is True
    return {"case": name, "command": cmd[-4:], "rc": r.returncode,
            "expect_ok": expect_ok, "result": "PASS" if ok else "FAIL",
            "summary": extra.strip(), "stdout_tail": (r.stdout + r.stderr).strip()[-300:]}


def strict_checks():
    """用 recompute_final.py 的 req/ck 模拟 meta 字段缺失与哈希不符。"""
    rf = load(RECOMP, "rf_sim")
    rows = []
    for name, meta, key, checks_key in (
            ("JTL 哈希不符", {"jtl_sha256": "0" * 64, "jmeter_log_sha256": "1" * 64}, "jtl_sha256", "jtl_sha256_matches_meta"),
            ("JMeter 日志哈希不符", {"jtl_sha256": "1" * 64, "jmeter_log_sha256": "0" * 64}, "jmeter_log_sha256", "jmeter_log_sha256_matches_meta"),
            ("meta 字段缺失", {"jtl_sha256": "1" * 64}, "steady_duration_s", "meta.steady_duration_s")):
        checks, problems = {}, []
        if key == "steady_duration_s":
            rf.req(meta, key, checks, problems)
            passed = bool(problems) and checks.get("steady_duration_s", {}).get("match") is False
        else:
            actual = "1" * 64 if key == "jtl_sha256" else "1" * 64
            rf.ck(checks, checks_key, actual, rf.req(meta, key, checks, problems), problems)
            passed = any(not v["match"] for v in checks.values())
        rows.append({"case": name, "rc": 0 if passed else 1,
                     "expect_ok": False, "result": "PASS" if passed else "FAIL",
                     "summary": "严格检查捕获不一致：%s" % "; ".join(problems[:2]),
                     "command": ["recompute_final.py:req/ck"], "stdout_tail": ""})
    return rows


def main():
    cases = [
        run_stat("01 130/10/120 正式通过", 10, 130, expect_ok=True),
        run_stat("02 140/20/120 正式失败", 20, 140, expect_ok=False),
        run_stat("03 130/20/110 正式失败", 20, 130, expect_ok=False),
        run_stat("04 40/10/30 无标记失败", 10, 40, expect_ok=False),
        run_stat("05 40/10/30 冒烟允许", 10, 40, allow=True, run_id="smoke_sim", expect_ok=True),
        run_stat("06 非标准放入正式 run_id 失败", 10, 40, allow=True,
                 run_id="r20261213_2047", expect_ok=False),
        run_stat("07 窗口起点与日志不符", 10, 130, log_shift_ms=5000, expect_ok=False),
        run_stat("08 窗口终点与日志不符", 10, 130, log_shift_ms=-5000, expect_ok=False),
    ] + strict_checks()
    doc = {
        "test": "统计协议模拟测试（vFinal 16.3）",
        "note": "合成 JTL/日志仅用于脚本验证，不进入正式汇总、报告主表或正式归档；"
                "JTL 与日志哈希场景通过 recompute_final.py 的 req/ck 严格检查函数模拟",
        "total": len(cases), "passed": sum(1 for c in cases if c["result"] == "PASS"),
        "rows": cases,
    }
    out = os.path.join(OUTDIR, "stat_protocol_sim_results.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for c in cases:
        print("%-38s %s rc=%d %s" % (c["case"], c["result"], c["rc"], c["summary"][:90]))
    print("\n%d/%d 场景符合预期；汇总 %s" % (doc["passed"], doc["total"], out))
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
