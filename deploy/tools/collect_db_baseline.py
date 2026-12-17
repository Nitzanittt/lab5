#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""只读采集数据库结构基线，生成 05_结果数据/SQL证据/db_baseline.json。

供 final_gate.py 第 12 项解析真实 JSON 结构（vFinal 11.2），而不是只检查文件存在或关键词。
口令经 stdin 写入容器内 600 权限 option file，绝不拼进 mysql -p；成功/失败都清理 option file。

用法（在包根目录）：
  export LAB5_PWD=... 或 LAB5_PWD_FILE=...（600），LAB5_KNOWN_HOSTS=...
  export MYSQL_ROOT_PASS=...
  python3 deploy/tools/collect_db_baseline.py
"""
import datetime
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ops  # noqa: E402

CNF = "/root/.lab5-baseline-my.cnf"
DOCKER = "lab5-mysql"
OUT = os.path.join("05_结果数据", "SQL证据", "db_baseline.json")
MARKS = ("VERSION", "ROWS", "INDEXES", "FOREIGN_KEYS", "COLUMNS", "PRODUCT_1550")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    root_pass = os.environ.get("MYSQL_ROOT_PASS", "")
    if not root_pass:
        sys.exit("缺少 MYSQL_ROOT_PASS")
    c, j = ops.client("C")
    try:
        cmd = "docker exec -i %s sh -c 'umask 077; cat > %s' && docker exec %s chmod 600 %s" % (
            DOCKER, CNF, DOCKER, CNF)
        si, so, se = c.exec_command(cmd, timeout=60)
        si.write("[client]\nuser=root\npassword=%s\n" % root_pass)
        si.flush()
        si.channel.shutdown_write()
        if so.channel.recv_exit_status() != 0:
            sys.exit("写入 option file 失败：" + se.read().decode("utf-8", "replace")[:200])
        parts = ["SELECT '---VERSION---'; SELECT VERSION();",
                 "SELECT '---ROWS---'; " + " UNION ALL ".join(
                     "SELECT '%s',COUNT(*) FROM oomall_demo.%s" % (t, t)
                     for t in ("goods_product", "goods_onsale", "goods_goods")) + ";",
                 "SELECT '---INDEXES---'; SELECT TABLE_NAME,INDEX_NAME,COLUMN_NAME "
                 "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='oomall_demo' "
                 "AND COLUMN_NAME IN ('product_id','relate_product_id') "
                 "ORDER BY TABLE_NAME,INDEX_NAME,SEQ_IN_INDEX;",
                 "SELECT '---FOREIGN_KEYS---'; SELECT CONSTRAINT_NAME,TABLE_NAME,COLUMN_NAME,REFERENCED_TABLE_NAME "
                 "FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA='oomall_demo' "
                 "AND REFERENCED_TABLE_NAME IS NOT NULL ORDER BY CONSTRAINT_NAME;",
                 "SELECT '---COLUMNS---'; SELECT TABLE_NAME,COLUMN_NAME,COLUMN_TYPE "
                 "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='oomall_demo' "
                 "AND COLUMN_NAME IN ('id','shop_id','product_id','relate_product_id','free_threshold',"
                 "'begin_time','end_time') ORDER BY TABLE_NAME,COLUMN_NAME;",
                 "SELECT '---PRODUCT_1550---'; SELECT id,shop_id,free_threshold "
                 "FROM oomall_demo.goods_product WHERE id=1550;"]
        q = ("docker exec %s mysql --defaults-extra-file=%s -N -B -e \"%s\""
             % (DOCKER, CNF, " ".join(parts)))
        _, so, se = c.exec_command(q, timeout=180)
        out = so.read().decode("utf-8", "replace")
        err = se.read().decode("utf-8", "replace")
        if so.channel.recv_exit_status() != 0:
            sys.exit("只读查询失败：" + err[:300])
        sections, cur = {}, None
        for line in out.splitlines():
            if line.startswith("---") and line.endswith("---"):
                cur = line.strip("-")
                sections[cur] = []
            elif cur and line.strip():
                sections[cur].append(line.split("\t"))
        doc = {
            "captured_at": datetime.datetime.now().astimezone().isoformat(),
            "source": "C 机 lab5-mysql 只读查询（option file 认证），非人工填写",
            "mysql_version": sections.get("VERSION", [[""]])[0][0],
            "rows": {r[0]: int(r[1]) for r in sections.get("ROWS", [])},
            "indexes": [{"table": r[0], "index": r[1], "column": r[2]}
                        for r in sections.get("INDEXES", [])],
            "foreign_keys": [{"constraint": r[0], "table": r[1], "column": r[2],
                              "referenced_table": r[3]}
                             for r in sections.get("FOREIGN_KEYS", [])],
            "columns": [{"table": r[0], "column": r[1], "type": r[2]}
                        for r in sections.get("COLUMNS", [])],
            "product_1550": ({"id": int(sections["PRODUCT_1550"][0][0]),
                              "shop_id": int(sections["PRODUCT_1550"][0][1]),
                              "free_threshold": int(sections["PRODUCT_1550"][0][2])}
                             if sections.get("PRODUCT_1550") else None),
            "dump_sha256": sha256(os.path.join("04_数据库", "oomall_demo.sql.gz")),
            "product_sql_sha256": sha256(os.path.join("04_数据库", "product.sql")),
        }
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print("DB_BASELINE_OK %s：version=%s rows=%s indexes=%d fks=%d"
              % (OUT, doc["mysql_version"], doc["rows"], len(doc["indexes"]),
                 len(doc["foreign_keys"])))
    finally:
        try:
            _, so, se = c.exec_command("docker exec %s rm -f %s" % (DOCKER, CNF), timeout=30)
            so.channel.recv_exit_status()
        except Exception:
            pass
        c.close()
        if j:
            j.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
