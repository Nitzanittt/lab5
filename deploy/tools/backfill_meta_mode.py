#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为当前正式 15 份 meta.json 追加 Join/主实验可识别字段（可追溯、幂等、不改测量值）。

vFinal 3.6 要求 meta 能区分 mode / target_container / prometheus_job，
4.2 要求 recompute_final.py 严格核对这些字段。历史正式 meta 由上一轮 run_one.sh 生成，
只含 version 与窗口等字段；本脚本按「目录来源 + version」确定性追加识别字段：

  主实验 jpa  -> mode=separate, target_container=lab5-jpa,       prometheus_job=lab5-jpa
  主实验 flux -> mode=r2dbc,    target_container=lab5-flux,      prometheus_job=lab5-flux
  Join    jpa -> mode=join,     target_container=lab5-jpa-join,  prometheus_job=lab5-jpa
  并追加 protocol_standard=true / nonstandard=false（正式批次，无冒烟数据）

严格约束：不删除、不修改任何已有键值；不触碰 JTL / JMeter 日志 / stat / mon / summary。
每次运行输出证据 05_结果数据/meta_mode_backfill.json（含每份 meta 修改前后 SHA-256）。

usage: python3 deploy/tools/backfill_meta_mode.py <包根目录>
"""
import glob
import hashlib
import json
import os
import sys
import time

CUR_MAIN = "r20261213_2047"
CUR_JOIN = "r_join_2047"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    plan = [
        (os.path.join(root, "05_结果数据", "主实验", CUR_MAIN), CUR_MAIN, "主实验"),
        (os.path.join(root, "05_结果数据", "Join补充实验", CUR_JOIN), CUR_JOIN, "Join"),
    ]
    records, changed = [], 0
    for d, rid, kind in plan:
        for mp in sorted(glob.glob(os.path.join(d, "*.meta.json"))):
            with open(mp, encoding="utf-8") as f:
                m = json.load(f)
            stem = os.path.basename(mp)[:-len(".meta.json")]
            ver, thr = stem.rsplit("_", 1)
            if kind == "主实验" and ver == "jpa":
                add = {"mode": "separate", "target_container": "lab5-jpa",
                       "prometheus_job": "lab5-jpa"}
            elif kind == "主实验" and ver == "flux":
                add = {"mode": "r2dbc", "target_container": "lab5-flux",
                       "prometheus_job": "lab5-flux"}
            elif kind == "Join" and ver == "jpa":
                add = {"mode": "join", "target_container": "lab5-jpa-join",
                       "prometheus_job": "lab5-jpa"}
            else:
                raise SystemExit("未知 meta 类型：%s" % mp)
            add.update({"protocol_standard": True, "nonstandard": False})
            # 严格性检查：已有字段与新字段冲突则中止（不覆盖历史证据）
            conflicts = {k: (m[k], v) for k, v in add.items() if k in m and m[k] != v}
            if conflicts:
                raise SystemExit("已有字段冲突，中止：%s %s" % (mp, conflicts))
            if m.get("run_id") != rid:
                raise SystemExit("meta run_id 与目录不符：%s" % mp)
            before = sha256(mp)
            missing = [k for k in add if k not in m]
            if missing:
                m.update(add)
                with open(mp, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(m, f, ensure_ascii=False, indent=1)
                    f.write("\n")
                changed += 1
            records.append({
                "meta": os.path.relpath(mp, root).replace(os.sep, "/"),
                "run_id": rid, "kind": kind, "version": ver, "threads": int(thr),
                "added_fields": sorted(missing),
                "sha256_before": before, "sha256_after": sha256(mp),
                "existing_keys_unchanged": True,
            })
    ev = os.path.join(root, "05_结果数据", "meta_mode_backfill.json")
    with open(ev, "w", encoding="utf-8", newline="\n") as f:
        json.dump({
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "purpose": "vFinal 3.6：为正式 meta 追加 mode/target_container/prometheus_job/协议标记；"
                       "不删除、不修改任何已有键值，不触碰 JTL/日志/stat/mon/summary",
            "total": len(records), "changed": changed, "records": records,
        }, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print("meta 追加识别字段：共 %d 份，本次变更 %d 份；证据 %s" % (len(records), changed, ev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
