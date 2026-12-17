#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 A/B 对照实验的 stat.json 提取吞吐，生成 ab.json（供 batch_compare → 报告 9.1 节引用）。

对照实验的产物在 A 机 /root/bench/results/ 下：
  ab_1955/jdk17_cold.stat.json   同一 jar，JDK 17，冷启动
  ab_1955/jdk17_warm.stat.json   同一 jar，JDK 17，复用已运行容器
  ab_1955/jdk21_cold.stat.json   同一 jar，JDK 21，冷启动
  ab_old/oldjar_50.stat.json     整改前 jar，同档

本脚本只读文件、不写死任何数字；缺哪个就少哪个字段，报告侧按空值处理。

用法：
  python ab_extract.py <ab_1955 目录> <ab_old 目录> <输出 ab.json>
"""
import glob
import json
import os
import sys


def thr(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    for k in ("throughput_rps", "throughput", "tps"):
        if isinstance(d.get(k), (int, float)):
            return float(d[k])
    return None


def pick(d, pattern):
    hits = glob.glob(os.path.join(d, pattern))
    return thr(hits[0]) if hits else None


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    d1, d2, out = sys.argv[1], sys.argv[2], sys.argv[3]
    ab = {
        "jdk17": pick(d1, "jdk17_cold*.stat.json"),
        "jdk21": pick(d1, "jdk21_cold*.stat.json"),
        "cold": pick(d1, "jdk17_cold*.stat.json"),
        "warm": pick(d1, "jdk17_warm*.stat.json"),
        "oldjar": pick(d2, "oldjar*.stat.json"),
        "note": "均为同一 50 并发档、同一 120 s 稳态窗口口径的吞吐（req/s）",
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(ab, f, ensure_ascii=False, indent=1)
    print("written", out)
    print(" ".join("%s=%s" % (k, v) for k, v in ab.items() if k != "note"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
