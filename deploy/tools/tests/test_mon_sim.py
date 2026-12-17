#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mon.py 模拟测试（vFinal 16.4），12 个场景，可重复执行。

用注入的 Prometheus query_range 响应（本地 HTTP mock，不发真实实验请求）+ 直接调用
mon.py 的函数与 main()，覆盖 mysql_up、CPU idle/核心/mode/核数、Counter reset/边界、
Gauge 覆盖、Join job 映射等。

输出 05_结果数据/模拟测试/mon_sim_results.json。
用法：python3 deploy/tools/tests/test_mon_sim.py <包根>
"""
import importlib.util
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
MON = os.path.join(ROOT, "deploy", "bench", "mon.py")
OUTDIR = os.path.join(ROOT, "05_结果数据", "模拟测试")
sp = importlib.util.spec_from_file_location("mon_sim", MON)
mon = importlib.util.module_from_spec(sp)
sp.loader.exec_module(mon)

T0 = 1797165529.403           # 窗口起点（秒）
N = 121                       # 含一个边界点的共同时间戳数


def ts(i):
    return T0 + i


def cpu_series(ncpu=2, omit_idle=False, omit_mode_core=None, nproc_mismatch=False,
               negative=False, include_guest=False):
    modes = list(mon.CPU_MODES_REQUIRED)
    if omit_idle:
        modes.remove("idle")
    out = []
    cpus = range(ncpu)
    for cpu in cpus:
        for mode in modes:
            if omit_mode_core == (str(cpu), mode):
                continue
            vals = []
            for i in range(N):
                base = i * (0.2 if mode == "idle" else 0.02)
                if negative and mode == "user" and i == N - 1:
                    base -= 100.0     # 制造负增量（counter reset）
                vals.append([ts(i), str(round(base, 3))])
            out.append({"metric": {"cpu": str(cpu), "mode": mode,
                                   "host": "B-app", "job": "node"},
                        "values": vals})
    if include_guest:
        for cpu in cpus:
            out.append({"metric": {"cpu": str(cpu), "mode": "guest", "host": "B-app"},
                        "values": [[ts(i), str(i * 0.02)] for i in range(N)]})
    return out


def gauge_series(value=1.0, n=120):
    return [{"metric": {"job": "lab5-jpa", "instance": "x"},
             "values": [[ts(i), str(value)] for i in range(n)]}]


class MockHandler(BaseHTTPRequestHandler):
    cfg = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        expr = (q.get("query") or [""])[0]
        c = self.cfg
        if "mysql_up" in expr:
            series = gauge_series(0.0 if c.get("db_down") else 1.0,
                                  n=0 if c.get("db_missing") else 120)
        elif "node_cpu_seconds_total" in expr:
            series = cpu_series(ncpu=c.get("ncpu", 2), omit_idle=c.get("omit_idle"),
                                omit_mode_core=c.get("omit_mode_core"),
                                negative=c.get("negative"),
                                include_guest=c.get("guest", False))
        elif "seconds_count" in expr or "seconds_sum" in expr or "questions" in expr:
            series = [{"metric": {"job": "lab5-jpa"},
                       "values": [[ts(i), str(i * 10.0)] for i in range(N)]}]
        else:
            series = gauge_series(0.25)
        body = json.dumps({"status": "success",
                          "data": {"resultType": "matrix", "result": series}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PROM = "http://127.0.0.1:%d" % srv.server_address[1]


def run_main(name, cfg, job="lab5-jpa", expect_rc=0, expect_job=None):
    MockHandler.cfg = cfg
    out = os.path.join(OUTDIR, "_mon_sim.json")
    old = sys.argv
    sys.argv = ["mon.py", job, str(int(T0 * 1000)), str(int((T0 + 120) * 1000)), out, PROM]
    try:
        rc = mon.main()
    finally:
        sys.argv = old
    d = json.load(open(out, encoding="utf-8"))
    ok = rc == expect_rc
    if expect_job:
        ok = ok and d.get("job") == expect_job
    if expect_rc == 0:
        ok = ok and not d.get("missing_required")
    return {"case": name, "rc": rc, "expect_rc": expect_rc,
            "missing_required": d.get("missing_required"),
            "db_up_check": d.get("db_up_check"), "job": d.get("job"),
            "job_mapping": d.get("job_mapping"),
            "result": "PASS" if ok else "FAIL"}


def main():
    rows = []

    def unit(name, fn, expect):
        try:
            got = fn()
            ok = bool(expect(got))
            rows.append({"case": name, "rc": 0, "expect_rc": 0,
                         "result": "PASS" if ok else "FAIL", "detail": str(got)[:260]})
        except Exception as ex:
            rows.append({"case": name, "rc": 1, "expect_rc": 0,
                         "result": "FAIL", "detail": "%s: %s" % (type(ex).__name__, ex)})

    # 1–3 mysql_up
    unit("01 mysql_up=1 全窗口通过",
         lambda: mon.db_up_check([(ts(i), 1.0) for i in range(120)]),
         lambda v: v["ok"] and v["all_ones"] and v["n_points"] == 120)
    unit("02 mysql_up=0 失败",
         lambda: mon.db_up_check([(ts(i), 1.0) for i in range(119)] + [(ts(119), 0.0)]),
         lambda v: not v["ok"] and v["min"] == 0.0)
    unit("03 mysql_up 缺失失败",
         lambda: mon.db_up_check([]),
         lambda v: not v["ok"] and v["n_points"] == 0)
    # 4–6 CPU
    unit("04 CPU 缺少 idle 失败（不补 0）",
         lambda: mon.cpu_util(cpu_series(omit_idle=True), T0, T0 + 120),
         lambda v: v[0] is None and "idle" in (v[4].get("error") or ""))
    unit("05 某核心缺必要 mode 失败",
         lambda: mon.cpu_util(cpu_series(omit_mode_core=("0", "iowait")), T0, T0 + 120),
         lambda v: v[0] is None and "缺必要 mode" in (v[4].get("error") or ""))
    unit("06 CPU 核数与环境证据不符失败",
         lambda: mon.cpu_util(cpu_series(ncpu=3), T0, T0 + 120),
         lambda v: v[0] is None and "核数" in (v[4].get("error") or ""))
    # 7–9 Counter
    unit("07 Counter 正常递增通过",
         lambda: mon.counter_delta({ts(i): i * 10.0 for i in range(N)}, T0, T0 + 120),
         lambda v: v and v["delta"] > 0 and v["rate_per_s"] > 0 and not v["reset"])
    unit("08 Counter 负增量判 reset（不输出负速率）",
         lambda: mon.counter_delta({ts(i): (1000.0 + i * 10.0 if i < N - 1 else 5.0)
                                    for i in range(N)}, T0, T0 + 120),
         lambda v: v and v["reset"] and v["delta"] is None and v["rate_per_s"] is None)
    unit("09 Counter 边界采样不足返回 None",
         lambda: mon.counter_delta({ts(i): i * 10.0 for i in range(60, N)}, T0, T0 + 120),
         lambda v: v is None)
    # 10 Gauge 覆盖
    unit("10 Gauge 只有极少采样点不能判完整覆盖",
         lambda: mon.gauge_coverage([(ts(0), 1.0)], T0, T0 + 120),
         lambda v: not v["ok"] and v["n_points"] == 1)
    # 11–12 main() 真实链路 + Join job 映射
    rows.append(run_main("11 Join 调用使用 lab5-jpa job", {}, job="lab5-jpa-join",
                         expect_rc=0, expect_job="lab5-jpa"))
    rows.append(run_main("12 不存在 lab5-jpa-join target 不判 Join 失败", {},
                         job="lab5-jpa-join", expect_rc=0, expect_job="lab5-jpa"))
    # 附加：mysql_up=0 真实链路应非 0 退出
    rows.append(run_main("附加 mysql_up=0 全链路失败", {"db_down": True},
                         job="lab5-jpa", expect_rc=3))
    rows.append(run_main("附加 CPU 缺 idle 全链路失败", {"omit_idle": True},
                         job="lab5-jpa", expect_rc=3))
    rows.append(run_main("附加 guest 序列正确排除", {"guest": True},
                         job="lab5-jpa", expect_rc=0))
    srv.shutdown()
    doc = {"test": "mon.py 模拟测试（vFinal 16.4）",
           "note": "本地 HTTP mock 提供 query_range 响应，不访问实验 D 机 Prometheus；"
                   "合成数据仅用于验证判定逻辑，不进入正式 mon.json / summary / 报告",
           "total": len(rows), "passed": sum(1 for r in rows if r["result"] == "PASS"),
           "rows": rows}
    out = os.path.join(OUTDIR, "mon_sim_results.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for r in rows:
        print("%-46s %s rc=%s" % (r["case"], r["result"], r["rc"]))
    print("\n%d/%d 场景符合预期；汇总 %s" % (doc["passed"], doc["total"], out))
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
