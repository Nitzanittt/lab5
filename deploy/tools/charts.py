#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""出图（v2）：所有数值来自 summary.csv，不硬编码任何结果。

图1 吞吐量-并发      图2 P99-并发
图3 平均响应时间-并发 图4 资源（应用CPU / 堆 / 主机CPU）
"""
import csv
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

for cand in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
             "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"):
    if os.path.exists(cand):
        font_manager.fontManager.addfont(cand)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=cand).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False

C_JPA, C_FLUX = "#c0392b", "#2471a3"


def load(run_dir):
    with open(os.path.join(run_dir, "summary.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    idx = {}
    for r in rows:
        idx.setdefault(r["version"], {})[int(r["threads"])] = r
    return idx


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def series(idx, ver, key):
    d = idx.get(ver, {})
    xs = sorted(d)
    ys = [num(d[x][key]) for x in xs]
    pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
    return [p[0] for p in pts], [p[1] for p in pts]


def line(ax, idx, key, ylabel, title):
    for ver, color, name in (("jpa", C_JPA, "Spring MVC + JPA"), ("flux", C_FLUX, "WebFlux + R2DBC")):
        xs, ys = series(idx, ver, key)
        if xs:
            ax.plot(xs, ys, marker="o", color=color, label=name)
    ax.set_xscale("log")
    ax.set_xticks(sorted({x for ver in idx for x in idx[ver]}))
    ax.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    ax.set_xlabel("并发线程数")
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(alpha=0.3)
    ax.legend()


def main():
    run_dir, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    idx = load(run_dir)
    paths = []

    for fname, key, ylabel, title in [
        ("fig1_throughput.png", "throughput", "吞吐量（req/s）", "图1 稳态吞吐量随并发变化"),
        ("fig2_p99.png", "p99_ms", "P99 响应时间（ms）", "图2 P99 响应时间随并发变化"),
        ("fig3_avg.png", "avg_ms", "平均响应时间（ms）", "图3 平均响应时间随并发变化"),
    ]:
        fig, ax = plt.subplots(figsize=(7, 4.2), dpi=150)
        line(ax, idx, key, ylabel, title)
        p = os.path.join(outdir, fname)
        fig.tight_layout(); fig.savefig(p); plt.close(fig)
        paths.append(p)

    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8), dpi=150)
    line(axes[0], idx, "app_cpu_mean", "进程 CPU（占整机容量比例，0..1）", "应用进程 CPU 均值（2 核机器）")
    line(axes[1], idx, "heap_mib_mean", "堆使用（MiB）", "JVM 堆使用均值（各池求和）")
    line(axes[2], idx, "host_b_cpu_pct", "整机 CPU 利用率（%）", "B 机整机 CPU")
    p = os.path.join(outdir, "fig4_resource.png")
    fig.tight_layout(); fig.savefig(p); plt.close(fig)
    paths.append(p)

    for p in paths:
        print("written", p, os.path.getsize(p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
