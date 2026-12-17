#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接口契约验证（v2 整改版）

与旧脚本的区别：
  1. 不再只比较"两版本是否相同"，而是对每个用例断言**预期 HTTP 状态码 + 预期 errno**，
     再比较 errmsg 与响应体；两边一起错也会被判 FAIL。
  2. 两个版本**依次**启动（实验手册要求：不能同时占用 CPU/内存/连接池），
     每个版本单独跑完全部用例、落盘，再切换另一个版本。
  3. 用例覆盖：平台查询、本店查询、越权、不存在、空关联、无有效在售、非法 id、
     无身份、畸形 JSON、重复字段、缺 departId、负 departId、超范围 departId、尾随内容。

usage（在 A 上）：
    python3 contract.py <run_id> [--keep-running jpa|flux]
输出：
    results/<run_id>/contract.json
    results/<run_id>/raw_<port>.tsv
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

B = os.environ.get("B", "172.31.9.91")
KEY = os.environ.get("KEY", "/root/.ssh/id_b2b")
BASE = os.environ.get("BASE", "/root/bench")
PORTS = {"jpa": 8081, "flux": 8082}
CONTAINERS = ["lab5-jpa", "lab5-flux", "lab5-jpa-join"]

AUTH = {
    "platform": '{"id":2,"name":"a","departId":0}',
    "shop10": '{"id":3,"name":"b","departId":10}',
    "shop5": '{"id":4,"name":"c","departId":5}',
    "shop1": '{"id":6,"name":"d","departId":1}',
    "malformed": "{",
    "dup": '{"id":2,"departId":0,"departId":10}',
    "missing": '{"id":2,"name":"a"}',
    "negative": '{"id":2,"name":"a","departId":-1}',
    "huge": '{"id":2,"name":"a","departId":4294967296}',
    "trailing": '{"id":2,"name":"a","departId":0} extra',
    None: None,
}

# (用例, 路径, 身份, 预期状态码, 预期 errno, 额外断言)
CASES = [
    ("platform-any",        "/products/1550",     "platform", 200, 0,  None),
    ("own-shop",            "/products/1550",     "shop10",   200, 0,  None),
    ("cross-shop",          "/products/1550",     "shop5",    403, 17, None),
    ("not-exist",           "/products/99999999", "platform", 404, 4,  None),
    ("empty-relation",      "/products/2607",     "shop5",    200, 0,  "empty_other_product"),
    ("no-active-onsale",    "/products/2449",     "shop1",    200, 0,  "no_price_field"),
    ("illegal-id",          "/products/abc",      "platform", 400, 10, None),
    ("no-auth",             "/products/1550",     None,       401, 15, None),
    ("malformed-json",      "/products/1550",     "malformed",401, 15, None),
    ("duplicate-field",     "/products/1550",     "dup",      401, 15, None),
    ("missing-departId",    "/products/1550",     "missing",  401, 15, None),
    ("negative-departId",   "/products/1550",     "negative", 401, 15, None),
    ("out-of-range-departId", "/products/1550",   "huge",     401, 15, None),
    ("trailing-token",      "/products/1550",     "trailing", 401, 15, None),
]


def ssh(cmd, timeout=120):
    p = subprocess.run(["ssh", "-i", KEY, "-o", "BatchMode=yes",
                        "-o", "StrictHostKeyChecking=yes", "root@" + B, cmd],
                       capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("ssh 失败：%s\n%s" % (cmd, p.stderr.strip()))
    return p.stdout


def stop_all():
    ssh("docker stop %s >/dev/null 2>&1 || true; docker ps --format '{{.Names}}'" % " ".join(CONTAINERS))


def start_only(version):
    stop_all()
    ssh("docker start lab5-%s >/dev/null" % version)
    running = [x for x in ssh("docker ps --format '{{.Names}}'").split() if x]
    if running != ["lab5-" + version]:
        raise RuntimeError("同时运行的容器应只有 lab5-%s，实际：%s" % (version, running))
    port = PORTS[version]
    for _ in range(60):
        try:
            with urllib.request.urlopen("http://%s:%d/actuator/health" % (B, port), timeout=3) as r:
                if r.status == 200:
                    return
        except Exception:
            pass
        time.sleep(2)
    raise RuntimeError("lab5-%s 健康检查未通过" % version)


def call(port, path, auth):
    req = urllib.request.Request("http://%s:%d%s" % (B, port, path))
    if auth:
        req.add_header("Authorization", AUTH[auth])
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def semantic_ok(kind, body):
    try:
        d = json.loads(body.decode("utf-8"))
    except Exception:
        return False, "响应不是 JSON"
    data = d.get("data")
    if kind == "empty_other_product":
        if not isinstance(data, dict):
            return False, "data 缺失"
        op = data.get("otherProduct")
        return (op == []), "otherProduct=%r" % (op,)
    if kind == "no_price_field":
        if not isinstance(data, dict):
            return False, "data 缺失"
        return ("price" not in data), "price 字段存在=%r" % ("price" in data,)
    return True, ""


def run_version(run_id, version, outdir):
    start_only(version)
    port = PORTS[version]
    rows = []
    for name, path, auth, exp_code, exp_errno, sem in CASES:
        code, body = call(port, path, auth)
        try:
            j = json.loads(body.decode("utf-8"))
        except Exception:
            j = {}
        errno = j.get("errno")
        errmsg = j.get("errmsg")
        sem_ok, sem_detail = semantic_ok(sem, body) if sem else (True, "")
        rows.append({
            "case": name, "path": path, "auth": auth if auth else "none",
            "code": code, "errno": errno, "errmsg": errmsg,
            "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
            "expected_code": exp_code, "expected_errno": exp_errno,
            "code_ok": code == exp_code,
            "errno_ok": errno == exp_errno,
            "semantic_ok": sem_ok, "semantic_detail": sem_detail,
        })
    with open(os.path.join(outdir, "raw_%d.tsv" % port), "w", encoding="utf-8") as f:
        f.write("case\tcode\terrno\terrmsg\tbytes\tsha256\n")
        for r in rows:
            f.write("%s\t%s\t%s\t%s\t%s\t%s\n" % (r["case"], r["code"], r["errno"],
                                                 r["errmsg"], r["bytes"], r["sha256"]))
    return rows, port


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    run_id = sys.argv[1]
    keep = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--keep-running" else None
    outdir = os.path.join(BASE, "results", run_id)
    os.makedirs(outdir, exist_ok=True)

    print("== 依次验证两版本（同一时刻只有一个在运行）==")
    jpa_rows, _ = run_version(run_id, "jpa", outdir)
    print("   jpa 用例完成 %d 条" % len(jpa_rows))
    flux_rows, _ = run_version(run_id, "flux", outdir)
    print("   flux 用例完成 %d 条" % len(flux_rows))
    if keep:
        start_only(keep)
        print("   保留运行：lab5-%s" % keep)
    else:
        stop_all()
        print("   已停止全部应用容器")

    cases = []
    fail = []
    for a, b in zip(jpa_rows, flux_rows):
        identical = a["sha256"] == b["sha256"]
        ok = (a["code_ok"] and a["errno_ok"] and a["semantic_ok"]
              and b["code_ok"] and b["errno_ok"] and b["semantic_ok"]
              and identical and a["errmsg"] == b["errmsg"])
        rec = {"case": a["case"], "path": a["path"], "auth": a["auth"],
               "expected": {"code": a["expected_code"], "errno": a["expected_errno"]},
               "jpa": {k: a[k] for k in ("code", "errno", "errmsg", "bytes", "sha256")},
               "flux": {k: b[k] for k in ("code", "errno", "errmsg", "bytes", "sha256")},
               "identical": identical, "pass": ok}
        if a["semantic_detail"] or b["semantic_detail"]:
            rec["semantic"] = {"jpa": a["semantic_detail"], "flux": b["semantic_detail"]}
        cases.append(rec)
        if not ok:
            fail.append(a["case"])
        print("  %-22s 预期 %s/%s | jpa %s/%s | flux %s/%s | 响应体%s | %s"
              % (a["case"], a["expected_code"], a["expected_errno"],
                 a["code"], a["errno"], b["code"], b["errno"],
                 "一致" if identical else "不一致", "PASS" if ok else "FAIL"))

    result = {
        "run_id": run_id,
        "sequential": True,
        "cases": cases,
        "all_pass": not fail,
        "failed_cases": fail,
        "note": "每个用例都断言了预期状态码与 errno，再比较两版本 errmsg 与响应体是否逐字节一致。",
    }
    with open(os.path.join(outdir, "contract.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("\n结果：%s（失败：%s）" % ("全部通过" if not fail else "存在失败", fail or "无"))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
