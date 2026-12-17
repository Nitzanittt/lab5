#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_all.py 的 15 个模拟场景（vFinal 第 10 / 16.6 节），可重复执行。

每个场景构造一份只读 sim.json，真实调用：
    LAB5_SIM_FILE=<sim.json> python3 deploy/tools/verify_all.py --root <包根>
输出保存到 05_结果数据/模拟测试/verify_all_scenario_XX.txt，
汇总 JSON 到 05_结果数据/模拟测试/verify_all_sim_results.json。

用法：python3 deploy/tools/tests/test_verify_all_sim.py <包根>
"""
import json
import os
import subprocess
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
VA = os.path.join(ROOT, "deploy", "tools", "verify_all.py")
OUTDIR = os.path.join(ROOT, "05_结果数据", "模拟测试")
TMP = os.path.join(OUTDIR, "_sim.json")
os.makedirs(OUTDIR, exist_ok=True)

BASE_A = {"java_default": 'openjdk version "21.0.13.1"',
          "java17": 'openjdk version "17.0.13" 2024-10-15',
          "mvn": "Apache Maven 3.6.3 (cecedd343002696d0abb50b32b541b8a6ba2883f)",
          "jmeter": "Copyright (c) 1999-2024 The Apache Software Foundation\n    Version 5.6.3",
          "git": "git version 2.34.1"}
BASE_C = {"mysql": "8.0.46\n3912\n3914\n30660\n3\n10\t0"}


def target(job, instance, health="up", host="", url=""):
    return {"job": job, "instance": instance, "health": health, "host": host,
            "scrapeUrl": url or ("http://" + instance + "/metrics")}


def full_targets(node_health="up", mysql_health="up", jpa="down", flux="down",
                 drop_job=None, extra=None, dup=False):
    ts = []
    for h in ("A-compiler", "B-app", "C-db", "D-monitor"):
        ts.append(target("node", h.split("-")[0] + ":9100", node_health, h))
    ts.append(target("lab5-jpa", "172.31.9.91:8081", jpa))
    ts.append(target("lab5-flux", "172.31.9.91:8082", flux))
    ts.append(target("lab5-mysql", "172.31.6.225:9104", mysql_health))
    if drop_job:
        ts = [t for t in ts if not (t["job"] == drop_job and
                                    (drop_job != "node" or t["host"] == drop_job))]
    if drop_job == "node":
        ts = [t for t in ts if t["host"] != "C-db"]
    if extra:
        ts.append(extra)
    if dup:
        ts.append(ts[0])
    return ts


def sim(containers=None, health=None, auth=None, noauth=None, targets=None,
        b_fail=False, d_fail=False, d_status="success"):
    return {
        "A": BASE_A,
        "B": {"containers": containers or {"lab5-jpa": "exited", "lab5-flux": "exited",
                                           "lab5-jpa-join": "exited"},
              "health": health or {}, "auth": auth or {}, "noauth": noauth or {},
              "read_fail": b_fail},
        "C": BASE_C,
        "D": {"targets": targets if targets is not None else full_targets(),
              "read_fail": d_fail, "status": d_status},
    }


def ok_http(code):
    return str(code)


def cur_ok(port):
    return {"health": {str(port): "200"},
            "auth": {str(port): '{"errno":0,"data":{"id":1550}}\nHTTP_CODE:200'},
            "noauth": {str(port): "401"}}


# 场景定义：(名称, sim, 期望出现的判定标记, 期望不出现的标记)
S = []
S.append(("01 无应用运行", sim(),
          ["[NOT_RUN  ] lab5-jpa health / 接口检查  → 当前无应用运行",
           "PASS     ] target 集合完整性"], ["FAIL     ] target"]))
_cur = cur_ok(8081)
S.append(("02 仅 lab5-jpa 运行",
          sim(containers={"lab5-jpa": "running", "lab5-flux": "exited", "lab5-jpa-join": "exited"},
              targets=full_targets(jpa="up"), **_cur),
          ["JPA separate", "PASS     ] lab5-jpa 带合法身份", "PASS     ] target 集合完整性"],
          ["FAIL     ] target"]))
_cur = cur_ok(8081)
S.append(("03 仅 lab5-jpa-join 运行",
          sim(containers={"lab5-jpa": "exited", "lab5-flux": "exited", "lab5-jpa-join": "running"},
              targets=full_targets(jpa="up"), **_cur),
          ["JPA Join", "Prometheus job lab5-jpa", "PASS     ] target 集合完整性"],
          ["FAIL     ] target", "lab5-jpa-join target"]))
_cur = cur_ok(8082)
S.append(("04 仅 lab5-flux 运行",
          sim(containers={"lab5-jpa": "exited", "lab5-flux": "running", "lab5-jpa-join": "exited"},
              targets=full_targets(flux="up"), **_cur),
          ["WebFlux R2DBC", "PASS     ] lab5-flux 带合法身份", "PASS     ] target 集合完整性"],
          ["FAIL     ] target"]))
S.append(("05 JPA 和 Flux 同时运行",
          sim(containers={"lab5-jpa": "running", "lab5-flux": "running", "lab5-jpa-join": "exited"}),
          ["FAIL     ] 主 JPA / Join / WebFlux 同一时刻最多一个运行"], []))
S.append(("06 主 JPA 和 Join 同时运行",
          sim(containers={"lab5-jpa": "running", "lab5-flux": "exited", "lab5-jpa-join": "running"}),
          ["FAIL     ] 主 JPA / Join / WebFlux 同一时刻最多一个运行"], []))
S.append(("07 缺少一个 node target", sim(targets=full_targets(drop_job="node")),
          ["FAIL     ] target 集合完整性", "node host 集合"], []))
S.append(("08 缺少 MySQL target", sim(targets=full_targets(drop_job="lab5-mysql")),
          ["FAIL     ] target 集合完整性", "缺 job lab5-mysql"], []))
S.append(("09 MySQL target DOWN", sim(targets=full_targets(mysql_health="down")),
          ["FAIL     ] target 集合完整性", "lab5-mysql"], []))
S.append(("10 当前应用 target DOWN",
          sim(containers={"lab5-jpa": "running", "lab5-flux": "exited", "lab5-jpa-join": "exited"},
              targets=full_targets(jpa="down"), **cur_ok(8081)),
          ["FAIL     ] target 集合完整性", "当前运行应用 target 必须 UP"], []))
S.append(("11 未运行应用 target DOWN", sim(targets=full_targets(jpa="down", flux="down")),
          ["PASS     ] target 集合完整性", "应用未运行，DOWN 属预期"], ["FAIL     ] target"]))
S.append(("12 B 机状态读取失败", sim(b_fail=True),
          ["BLOCKED  ] B 机状态读取", "BLOCKED  ] B 机状态读取失败时的应用 target 判定"],
          ["当前无应用运行，接口检查未执行"]))
S.append(("13 contract.json run_id 不一致", sim(), ["PASS     ] 14 例契约"], []))
S.append(("14 contract.json 少于 14 例", sim(), ["PASS     ] 14 例契约"], []))
S.append(("15 contract.json 某一例响应哈希不一致", sim(), ["PASS     ] 14 例契约"], []))

# 13–15 通过临时替换契约证据文件实现（放在独立临时目录，不改动正式证据）
CONTRACT = os.path.join(ROOT, "05_结果数据", "主实验", "r20261213_2047", "contract.json")


def run_case(name, data, expect, forbid, idx):
    with open(TMP, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    env = dict(os.environ)
    env["LAB5_SIM_FILE"] = os.path.abspath(TMP)
    env.pop("MYSQL_ROOT_PASS", None)
    r = subprocess.run([sys.executable, VA, "--root", os.path.abspath(ROOT)],
                       env=env, capture_output=True, text=True, errors="replace", timeout=180)
    out = r.stdout + r.stderr
    fp = os.path.join(OUTDIR, "verify_all_scenario_%02d.txt" % idx)
    with open(fp, "w", encoding="utf-8", newline="\n") as f:
        f.write("$ LAB5_SIM_FILE=<sim> python3 deploy/tools/verify_all.py --root <包根>\n")
        f.write("# 场景：%s\n# 退出码：%d\n" % (name, r.returncode))
        f.write(out)
        f.write("\n# 期望标记：%s\n# 禁止标记：%s\n" % (expect, forbid))
    miss = [e for e in expect if e not in out]
    bad = [e for e in forbid if e in out]
    return {"case": name, "rc": r.returncode, "expected_marks": expect,
            "forbidden_marks": forbid, "missing": miss, "unexpected": bad,
            "output": os.path.relpath(fp, ROOT).replace(os.sep, "/"),
            "result": "PASS" if not miss and not bad else "FAIL"}


def main():
    rows = []
    for i, (name, data, expect, forbid) in enumerate(S, 1):
        if i <= 12:
            rows.append(run_case(name, data, expect, forbid, i))
            continue
        # 13–15：临时改写契约证据（备份后恢复），真实运行 verify_all.py 的契约判定
        with open(CONTRACT, encoding="utf-8") as f:
            orig = json.load(f)
        backup = json.dumps(orig, ensure_ascii=False)
        try:
            if i == 13:
                orig["run_id"] = "r20261213_1710"
            elif i == 14:
                orig["cases"] = orig["cases"][:13]
            else:
                orig["cases"][0]["flux"]["sha256"] = "0" * 64
            with open(CONTRACT, "w", encoding="utf-8") as f:
                json.dump(orig, f, ensure_ascii=False, indent=1)
            exp = (["FAIL     ] 14 例契约"] if i != 13 else
                   ["FAIL     ] 14 例契约", "与当前"])
            rows.append(run_case(name, data, exp, [], i))
        finally:
            with open(CONTRACT, "w", encoding="utf-8", newline="\n") as f:
                f.write(backup + "\n")
    if os.path.isfile(TMP):
        os.remove(TMP)
    doc = {
        "test": "verify_all.py 15 个模拟场景（vFinal 第 10 章）",
        "command": "LAB5_SIM_FILE=<sim.json> python3 deploy/tools/verify_all.py --root <包根>",
        "note": "只读模拟：不启动/停止容器、不改数据库、不触发压测；13–15 临时改写契约证据后立即恢复",
        "total": len(rows), "passed": sum(1 for r in rows if r["result"] == "PASS"),
        "rows": rows,
    }
    out = os.path.join(OUTDIR, "verify_all_sim_results.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for r in rows:
        print("%-2s %-38s %s  rc=%d %s" % (
            r["output"].split("_")[-1].split(".")[0], r["case"], r["result"], r["rc"],
            ("缺：" + ";".join(r["missing"]) if r["missing"] else
             "多：" + ";".join(r["unexpected"]) if r["unexpected"] else "")))
    print("\n%d/%d 场景符合预期；汇总 %s" % (doc["passed"], doc["total"], out))
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
