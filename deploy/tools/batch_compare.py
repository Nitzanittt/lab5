#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 batch_compare.json：把多个批次的同档吞吐对齐，供报告 9.1 节引用。

协议：本脚本只做"读文件 + 对齐"，不写死任何吞吐数字；对照结果缺失时
对应字段留空，报告侧按空值处理（不编造）。

用法：
  python batch_compare.py <归档目录> <当前目录> <输出json> [ab_dir] [中间批目录]

  归档目录/当前目录/中间批目录  形如 .../recomputed/r20261213_1710，内含 *.stat.json
  ab_dir                       可选，内含 ab_jvm.json / ab_oldjar.json / jmxab.json；
                               传 - 或省略则从当前目录的上级找
"""
import glob
import json
import os
import sys


def stat_thr(path):
    """从 stat.json 读吞吐与样本数。兼容两个键名。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    for k in ("throughput", "throughput_rps", "tps"):
        if k in d and d[k] is not None:
            try:
                return float(d[k])
            except (TypeError, ValueError):
                return None
    return None


def read_dir(d):
    """返回 {(version, threads): throughput}。文件名约定 <ver>_<threads>.stat.json。"""
    out = {}
    for p in glob.glob(os.path.join(d, "*.stat.json")):
        base = os.path.basename(p)[: -len(".stat.json")]
        if "_" not in base:
            continue
        ver, thr = base.rsplit("_", 1)
        try:
            thr = int(thr)
        except ValueError:
            continue
        t = stat_thr(p)
        if t is not None:
            out[(ver, thr)] = t
    return out


def load_ab(ab_dir):
    """读 A/B 对照结果，缺失项返回空字典（不得编造）。

    优先读 ab_extract.py 生成的 ab.json（键：jdk17/jdk21/cold/warm/oldjar），
    否则尝试旧的 ab_jvm.json / ab_oldjar.json / jmxab.json。
    """
    p = os.path.join(ab_dir, "ab.json")
    if os.path.isfile(p):
        try:
            d = json.load(open(p, encoding="utf-8"))
            return {k: float(v) for k, v in d.items()
                    if isinstance(v, (int, float))}
        except Exception:
            pass
    ab = {}
    for name, key_map in (
        ("ab_jvm.json", {"jdk17": ("jdk17", "temurin17"), "jdk21": ("jdk21", "temurin21")}),
        ("ab_oldjar.json", {"oldjar": ("throughput", "oldjar", "tps")}),
        ("jmxab.json", {"jmx_old": ("old", "jmx_old"), "jmx_new": ("new", "jmx_new")}),
    ):
        p = os.path.join(ab_dir, name)
        if not os.path.isfile(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for out_key, cands in key_map.items():
            for c in cands:
                if isinstance(d.get(c), (int, float)):
                    ab[out_key] = float(d[c])
                    break
        # 冷/热可能在同一文件里
        for c, ok in (("cold", "cold"), ("warm", "warm")):
            if isinstance(d.get(c), (int, float)):
                ab[ok] = float(d[c])
    return ab


def find_ab_dir(cur):
    for cand in (os.path.join(cur, "ab"),
                 os.path.join(cur, os.pardir, "ab"),
                 os.path.join(cur, os.pardir, os.pardir, "ab")):
        if os.path.isdir(cand):
            return cand
    return cur


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    arch_dir, cur_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
    ab_dir = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] not in ("", "-") else find_ab_dir(cur_dir)
    mid_dir = sys.argv[5] if len(sys.argv) > 5 else ""

    a = read_dir(arch_dir)
    c = read_dir(cur_dir)
    mid = read_dir(mid_dir) if mid_dir and os.path.isdir(mid_dir) else {}
    if not a or not c:
        print("ERROR: 归档或当前目录没有可读的 *.stat.json")
        print("  arch=%s -> %d 份" % (arch_dir, len(a)))
        print("  cur =%s -> %d 份" % (cur_dir, len(c)))
        return 1

    tiers = sorted({t for (_, t) in list(a) + list(c) + list(mid)})
    rows = []
    for t in tiers:
        rows.append({
            "threads": t,
            "jpa_now": c.get(("jpa", t)),
            "jpa_archive": a.get(("jpa", t)),
            "jpa_mid": mid.get(("jpa", t)),
            "flux_now": c.get(("flux", t)),
            "flux_archive": a.get(("flux", t)),
            "flux_mid": mid.get(("flux", t)),
        })

    ab = load_ab(ab_dir)
    rtt = None
    rp = os.path.join(ab_dir, "rtt.json")
    if os.path.isfile(rp):
        try:
            rtt = float(json.load(open(rp, encoding="utf-8")).get("rtt_ms"))
        except Exception:
            rtt = None

    doc = {
        "archive_run_id": os.path.basename(os.path.normpath(arch_dir)),
        "current_run_id": os.path.basename(os.path.normpath(cur_dir)),
        "mid_run_id": (os.path.basename(os.path.normpath(mid_dir)) if mid else ""),
        "note": "各列均为 [start+ramp, start+total) 左闭右开、分母 120 s 口径重算后的值",
        "rows": rows,
        "ab": ab,
        "rtt_ms": rtt,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)

    print("written", out)
    print("归档 %s：%d 档；当前 %s：%d 档；中间 %s：%d 档" %
          (doc["archive_run_id"], len(a), doc["current_run_id"], len(c),
           doc["mid_run_id"] or "-", len(mid)))
    hdr = "%-6s %11s %11s %11s %11s %11s %11s" % ("并发", "JPA归档", "JPA中间", "JPA本批",
                                                  "Flux归档", "Flux中间", "Flux本批")
    print(hdr)
    for r in rows:
        def s(v):
            return "-" if v is None else "%.1f" % v
        print("%-6d %11s %11s %11s %11s %11s %11s" % (
            r["threads"], s(r["jpa_archive"]), s(r["jpa_mid"]), s(r["jpa_now"]),
            s(r["flux_archive"]), s(r["flux_mid"]), s(r["flux_now"])))
    if ab:
        print("A/B 对照：", json.dumps(ab, ensure_ascii=False))
    else:
        print("A/B 对照：未找到 ab_*.json（9.1 节对应条目将留空，不编造）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
