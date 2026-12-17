#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Join 脚本模拟测试 —— 断言端（vFinal 16.5），11 个场景。

执行与断言分离：
  1) bash deploy/tools/tests/run_join_sim.sh <包根>
     在隔离临时目录里用 stub docker / stub scp 真实执行 join_setup.sh 的 6 个分支，
     输出 05_结果数据/模拟测试/join_setup_scenario_01..06.txt。
  2) python3 deploy/tools/tests/test_join_scripts_sim.py <包根>
     读取上述场景输出做断言，并对 run_one.sh / verify_all.py / driver_join.sh 做
     调用链静态断言；汇总写入 join_scripts_sim_results.json。

拆开的原因：当前受限沙箱禁止 Python 子进程拉起 bash（会被转成 wsl.exe 并被拦截），
由 shell 通道执行脚本是唯一可行且不涉及任何绕过的方式。两类断言都不等同 B 机部署实测。
"""
import json
import os
import re
import sys

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
OUTDIR = os.path.join(ROOT, "05_结果数据", "模拟测试")
RESULTS = []


def collect(idx):
    """读取执行端生成的场景记录，返回 (rc, output, docker_calls, relpath)。"""
    fp = os.path.join(OUTDIR, "join_setup_scenario_%02d.txt" % idx)
    if not os.path.isfile(fp):
        raise SystemExit("缺少场景输出 %s；请先运行 run_join_sim.sh" % fp)
    text = open(fp, encoding="utf-8").read()
    m = re.search(r"^# 退出码：(\d+)\s*$", text, re.M)
    if not m:
        raise SystemExit("场景记录缺少退出码：%s" % fp)
    rc = int(m.group(1))
    if "--- docker 调用 ---" in text:
        body, calls = text.split("--- docker 调用 ---", 1)
    else:
        body, calls = text, ""
    return rc, body, calls.strip().splitlines()[:12], os.path.relpath(fp, ROOT).replace(os.sep, "/")


def run_setup(idx, name, expect_ok, expect_out=(), forbid_out=()):
    rc, out, calls, rel = collect(idx)
    ok = (rc == 0) == expect_ok
    ok = ok and all(x in out for x in expect_out)
    ok = ok and not any(x in out for x in forbid_out)
    RESULTS.append({"case": name,
                    "kind": "脚本真实执行（stub docker 注入，shell 通道驱动）",
                    "rc": rc, "expect_ok": expect_ok,
                    "result": "PASS" if ok else "FAIL",
                    "output": rel, "docker_calls": calls})


def static(name, path, expect=(), forbid=(), note=""):
    t = open(os.path.join(ROOT, path), encoding="utf-8").read()
    ok = all(x in t for x in expect) and not any(x in t for x in forbid)
    RESULTS.append({"case": name, "kind": "调用链静态断言", "rc": 0,
                    "expect_ok": True, "result": "PASS" if ok else "FAIL",
                    "path": path, "note": note,
                    "missing": [x for x in expect if x not in t]})


def main():
    # --- join_setup.sh 六个分支的真实执行结果 ---
    run_setup(1, "01 Join 容器不存在：先检查再创建", True,
              expect_out=("无同名容器，直接创建", "容器状态=created（未启动"))
    run_setup(2, "02 Join 容器正在运行：不得强制删除", False,
              expect_out=("不会强制删除运行中容器",),
              forbid_out=("rm lab5-jpa-join",))
    run_setup(3, "03 Join 容器已停止且身份符合：核验后重建", True,
              expect_out=("身份核验通过", "容器状态=created（未启动"))
    rc4, out4, _, rel4 = collect(4)
    RESULTS.append({"case": "04 已停止但镜像/身份不符：中止不删除",
                    "kind": "脚本真实执行（stub docker 注入，shell 通道驱动）", "rc": rc4,
                    "expect_ok": False,
                    "result": "PASS" if rc4 != 0 and "立即中止，不做删除" in out4 else "FAIL",
                    "output": rel4})
    rc5, out5, calls5, rel5 = collect(5)
    # scp stub 返回 1，脚本在 set -e 下立即中止；断言未进入 docker create 阶段
    RESULTS.append({"case": "05 JAR 缺失或为空：失败",
                    "kind": "脚本真实执行（stub docker 注入，shell 通道驱动）", "rc": rc5,
                    "expect_ok": False,
                    "result": "PASS" if (rc5 != 0 and "不存在或为空" in out5
                                          and not any("create --name" in c for c in calls5)) else "FAIL",
                    "output": rel5, "docker_calls": calls5})
    run_setup(6, "06 创建后不自动启动", True,
              forbid_out=("docker start",))

    # --- 调用链静态断言 ---
    static("07 Join 正式运行只允许 Join 容器运行", "deploy/bench/run_one.sh",
           ('"$RUNNING" != "$TARGET"', '启动后运行中的实验应用应只有'),
           note="run_one.sh 启动前后各检查一次运行中实验应用")
    static("08 主 JPA / Flux / Join 同时运行必须失败", "deploy/tools/verify_all.py",
           ("最多一个运行", "len(running) <= 1"),
           note="verify_all.py check_B 三容器同一时刻最多一个")
    static("09 Join Prometheus job 复用 lab5-jpa，不新增第 8 个 target",
           "deploy/bench/run_one.sh", ("lab5-jpa-join", "PROM_JOB=lab5-jpa"),
           note="配合 00_环境证据/prometheus.yml 仅 7 个 target")
    static("10 Join meta 标记 mode=join、独立 run_id 目录", "deploy/bench/run_one.sh",
           ('"mode": "$MODE"', '"target_container": "$TARGET"', '"prometheus_job": "$PROM_JOB"'),
           note="driver_join.sh 使用独立 RID 目录")
    static("11 Join 五档顺序执行、失败即中止", "deploy/bench/driver_join.sh",
           ("for T in $TIERS", "TARGET_CONTAINER=lab5-jpa-join", "=== FAILED at join/$T，已中止 ===",
            'WARMUP="${WARMUP:-45}"'),
           note="五档 1 10 50 100 200，预热 45 s，130/10/120")

    doc = {"test": "Join 脚本模拟测试（vFinal 16.5）",
           "note": "前 6 项由 run_join_sim.sh 在隔离临时目录用 stub docker/scp 真实执行 join_setup.sh "
                   "分支（不接触真实 Docker/服务器）；后 5 项为调用链静态断言。两者都不等同 B 机部署实测。",
           "total": len(RESULTS), "passed": sum(1 for r in RESULTS if r["result"] == "PASS"),
           "rows": RESULTS}
    out = os.path.join(OUTDIR, "join_scripts_sim_results.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    for r in RESULTS:
        print("%-46s %-22s %s" % (r["case"], r["kind"], r["result"]))
    print("\n%d/%d 场景符合预期；汇总 %s" % (doc["passed"], doc["total"], out))
    return 0 if doc["passed"] == doc["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
