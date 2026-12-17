#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 MySQL general_log 抓取「一次业务请求实际发出的 SQL」，并区分业务 SELECT 与事务控制语句。

为什么需要它：`mysql_global_status_questions` 是**全局**计数器，包含应用的事务控制语句、
连接池校验语句以及 mysqld_exporter 自己的查询，不能当作"业务 SELECT 条数"。要证明
"两版本 SQL 数量与语义一致"，只能抓 general_log 逐条看。

做法（每个用例 × 每个版本）：
  1. log_output=TABLE，清空 mysql.general_log，打开 general_log
  2. 发一次 GET /products/{id}（带受控实验身份头）
  3. 立刻关闭 general_log
  4. 只取 user_host 含 demouser 的行（即应用连接），按首关键字分类：
        SELECT                      -> business_select
        SET/START TRANSACTION/...   -> txn_control
        其它                        -> other
  5. 写 JSON；同时保存原始 SQL 文本，便于人工核对

在 C（数据库机）上运行：
    MYSQL_PWD='...' python3 sql_evidence.py <out.json> [jpa_base] [flux_base]

注意：抓完必须关闭 general_log，否则每次请求都要写一张表，压测数据会被污染。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

MYSQL_PWD = os.environ.get("MYSQL_PWD")
if not MYSQL_PWD:
    print("需要 MYSQL_PWD 环境变量（root 口令）；本脚本不含默认口令", file=sys.stderr)
    sys.exit(2)

BASE = ["docker", "exec", "-e", "MYSQL_PWD=" + MYSQL_PWD, "lab5-mysql", "mysql", "-uroot", "-N", "-B"]

# (用例名, 商品 id, departId, 说明)
CASES = [
    ("platform-any",     "1550",     "0",  "平台管理员查任意店铺商品（9 条关联）"),
    ("own-shop",         "1550",     "10", "店铺 10 管理员查本店商品"),
    ("cross-shop",       "1550",     "3",  "店铺 3 管理员越权查店铺 10 的商品"),
    ("not-exist",        "99999999", "0",  "商品不存在"),
    ("no-active-onsale", "2449",     "1",  "商品存在但无有效在售"),
    ("empty-relation",   "2607",     "5",  "商品有在售但无关联商品"),
]

TXN_KEYWORDS = ("SET ", "START TRANSACTION", "COMMIT", "ROLLBACK", "BEGIN", "SAVEPOINT",
                "RELEASE SAVEPOINT")


def mysql(sql, timeout=30):
    p = subprocess.run(BASE + ["-e", sql], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("mysql 失败：%s\n%s" % (sql[:80], p.stderr.strip()[:300]))
    return p.stdout


def classify(argument):
    a = argument.strip()
    head = a.split(None, 1)[0].upper() if a else ""
    if head == "SELECT":
        # 连接池保活/校验语句不是业务查询，单独归类，避免把条数算多
        if re.match(r"(?is)^SELECT\s+(1|@@?\w+)\s*$", a) or re.match(r"(?is)^SELECT\s+1\s+FROM\s+DUAL\s*$", a):
            return "pool_validation"
        return "business_select"
    if a.upper().startswith(TXN_KEYWORDS):
        return "txn_control"
    return "other"


def http_get(url, depart_id, user_id="1"):
    body = json.dumps({"id": int(user_id), "name": "admin", "departId": int(depart_id)})
    req = urllib.request.Request(url, headers={"Authorization": body, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def errno_of(raw):
    try:
        return json.loads(raw).get("errno")
    except Exception:
        return None


def capture(base_url, pid, depart_id):
    mysql("SET GLOBAL general_log=0")
    mysql("SET GLOBAL log_output='TABLE'")
    mysql("TRUNCATE TABLE mysql.general_log")
    t0 = time.time()
    mysql("SET GLOBAL general_log=1")
    status, raw = http_get("%s/products/%s" % (base_url.rstrip("/"), pid), depart_id)
    mysql("SET GLOBAL general_log=0")
    rows = mysql(
        "SELECT event_time, thread_id, command_type, "
        "REPLACE(REPLACE(REPLACE(argument, CHAR(10), ' '), CHAR(13), ' '), CHAR(9), ' ') "
        "FROM mysql.general_log WHERE user_host LIKE '%%demouser%%' ORDER BY event_time")
    stmts = []
    for line in rows.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        ts, tid, ctype, argument = parts
        stmts.append({"event_time": ts, "thread_id": tid, "command_type": ctype,
                      "argument": argument, "kind": classify(argument)})
    return {
        "http_status": status,
        "errno": errno_of(raw),
        "response_head": raw[:300],
        "elapsed_s": round(time.time() - t0, 3),
        "statements": stmts,
        "business_select": sum(1 for s in stmts if s["kind"] == "business_select"),
        "txn_control": sum(1 for s in stmts if s["kind"] == "txn_control"),
        "pool_validation": sum(1 for s in stmts if s["kind"] == "pool_validation"),
        "other": sum(1 for s in stmts if s["kind"] == "other"),
    }


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/root/sql_evidence.json"
    jpa = sys.argv[2] if len(sys.argv) > 2 else "http://172.31.9.91:8081"
    flux = sys.argv[3] if len(sys.argv) > 3 else "http://172.31.9.91:8082"
    # 部署协议要求两个应用严格依次运行；因此可只抓一个版本（第 4 参数），
    # 分两轮采集后用 sql_merge.py 合并，任何时刻 B 上只有一个应用容器在运行。
    vers = (sys.argv[4] if len(sys.argv) > 4 else "jpa,flux").split(",")

    result = {"jpa_base": jpa, "flux_base": flux, "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "versions_captured": vers,
              "method": {
                  "how": "general_log(log_output=TABLE) + 单次 GET /products/{id}",
                  "filter": "只保留 user_host 含 demouser 的应用连接语句",
                  "classify": "SELECT=业务查询；SET/START TRANSACTION/COMMIT/ROLLBACK=事务控制；其余=other",
                  "caveat": "general_log 为语句级记录，不含服务器内部语句；两版本在同一数据库实例上抓取",
              },
              "cases": []}

    for name, pid, depart, desc in CASES:
        case = {"case": name, "product_id": pid, "depart_id": depart, "desc": desc, "versions": {}}
        for ver, base in (("jpa", jpa), ("flux", flux)):
            if ver not in vers:
                continue
            try:
                case["versions"][ver] = capture(base, pid, depart)
            except Exception as ex:
                case["versions"][ver] = {"error": "%s: %s" % (type(ex).__name__, ex)}
            print("[%s] %-16s %-4s select=%s txn=%s status=%s" % (
                name, pid, ver,
                case["versions"][ver].get("business_select", "-"),
                case["versions"][ver].get("txn_control", "-"),
                case["versions"][ver].get("http_status", "-")))
        a, b = case["versions"].get("jpa", {}), case["versions"].get("flux", {})
        # 单轮采集（依次运行协议）时由 sql_merge.py 计算跨版本断言，这里不越权比较
        if a and b and "error" not in a and "error" not in b:
            case["same_select_count"] = a["business_select"] == b["business_select"]
            case["same_status"] = a["http_status"] == b["http_status"]
            case["same_errno"] = a["errno"] == b["errno"]
            sa = [s["argument"] for s in a["statements"] if s["kind"] == "business_select"]
            sb = [s["argument"] for s in b["statements"] if s["kind"] == "business_select"]
            case["same_select_text"] = sa == sb
        result["cases"].append(case)

    mysql("SET GLOBAL general_log=0")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("written", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
