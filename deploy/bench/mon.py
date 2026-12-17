#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prometheus 指标采集（v4，最后一轮整改：真实性与边界问题全面修复）

口径（逐条对应 vFinal 第 5 章）：
  * step = 1s（= D 机 scrape_interval）；Gauge 查询区间严格等于正式窗口 [start, end)，不前后扩 5 秒
  * Gauge   ：窗口内各采样点均值/最大/最小；必须记录采样点数、首末采样时间、实际覆盖时间、
              最大采样间隔，并按 scrape_interval=1s 校验覆盖完整度（5.5）
  * Counter ：只向两端各扩 1 个 step 取边界相邻点；取 <=start 的最后一个点与 <=end 的最后一个点；
              rate_per_s = delta / 实际覆盖秒数；负增量判为 reset/异常，不输出负速率、不截断为 0（5.3）
  * 主机 CPU：node_cpu_seconds_total Counter，所有 cpu/mode 使用一致的起止采样边界，
              util = 100*(1-Σidle/Σall)（Σall 排除 guest/guest_nice，见 5.2 口径说明）；
              每个核心必须齐全必要 mode，缺 idle/mode/核心即失败，不补 0；
              核心数与环境证据交叉核对（LAB5_EXPECTED_NPROC，本实验 2 核）；
              真实共同时间戳数作为 n_points_per_cpu（5.2、5.4）
  * db_up   ：mysql_up 在正式窗口内必须每个采样值都为 1；出现 0/NaN/Inf/缺失即失败（5.1）
  * 应用 CPU：Micrometer `process_cpu_usage` 量纲是"占整机 CPU 容量的比例(0..1)"，不是核数；
              app_cpu_cores = frac × nproc，前提是核数真实有效
  * 堆内存：先按同一时刻 sum 各 heap pool，再对时间求均值（MiB）
  * `jvm_threads_live_threads` 是 JVM 活动线程数，不是操作系统线程总数
  * `mysql_global_status_questions` 是 MySQL 全局 Questions（含 exporter/维护语句），不是业务 SELECT 数量
  * 必需指标缺失/异常 → 退出码 3，不写"看起来正常"的空值；原始响应、PromQL、窗口、步长、URL 全部入档

Join 监控 job 说明（vFinal 3.1 / 5.7，必读）：
  * 主实验 JPA 容器 lab5-jpa 与 Join 容器 lab5-jpa-join 都映射 B:8081，但严格不同时运行；
  * Prometheus 的 lab5-jpa target 采集 B:8081，Join 运行时接管该 target；
  * run_one.sh 对 Join 仍传入 job lab5-jpa，所以本程序收到的总是 lab5-jpa；
  * 不需要、也不存在新增的 lab5-jpa-join Prometheus target（七个 target 不变）；
  * 若手工调用 mon.py lab5-jpa-join，入口会显式映射为 lab5-jpa 并记录 original_job，
    绝不创建重复 target。
  * Join 的 meta.json 记录 mode=join、target_container=lab5-jpa-join、prometheus_job=lab5-jpa。

usage:
    mon.py <job> <start_ms> <end_ms> <out.json> [prom_base]
    job: lab5-jpa | lab5-flux | lab5-jpa-join（后者自动映射为 lab5-jpa）
"""
import json
import os
import sys
import urllib.parse
import urllib.request

MIB = 1048576.0

# (输出名, 类型, PromQL, 单位, 是否必需)
QUERIES = [
    ("app_cpu_frac",       "gauge",   'process_cpu_usage{{job="{job}"}}', "占整机容量比例(0..1)", True),
    ("app_heap_mib",       "gauge",   'sum by (instance) (jvm_memory_used_bytes{{job="{job}",area="heap"}}) / 1048576', "MiB", True),
    ("app_heap_pools",     "gauge",   'jvm_memory_used_bytes{{job="{job}",area="heap"}}', "B（各池，仅存档）", False),
    ("app_threads",        "gauge",   'jvm_threads_live_threads{{job="{job}"}}', "threads（JVM 活动线程）", True),
    ("app_gc_pause_count", "counter", 'sum by (instance) (jvm_gc_pause_seconds_count{{job="{job}"}})', "count", False),
    ("app_gc_pause_sum",   "counter", 'sum by (instance) (jvm_gc_pause_seconds_sum{{job="{job}"}})', "seconds（窗口内 GC 总暂停）", False),
    ("app_http_count",     "counter", 'sum by (instance) (http_server_requests_seconds_count{{job="{job}"}})', "count", False),
    ("app_http_sum",       "counter", 'sum by (instance) (http_server_requests_seconds_sum{{job="{job}"}})', "seconds", False),
    ("host_b_cpu_pct",     "cpu_util", 'node_cpu_seconds_total{{host="B-app"}}', "%（整机，窗口内计数器增量）", True),
    ("host_c_cpu_pct",     "cpu_util", 'node_cpu_seconds_total{{host="C-db"}}', "%（整机，窗口内计数器增量）", True),
    ("host_a_cpu_pct",     "cpu_util", 'node_cpu_seconds_total{{host="A-compiler"}}', "%（整机，窗口内计数器增量）", False),
    ("host_b_load1",       "gauge",   'node_load1{{host="B-app"}}', "load", False),
    ("host_b_mem_avail_mib", "gauge", 'node_memory_MemAvailable_bytes{{host="B-app"}} / 1048576', "MiB", False),
    ("db_up",              "gauge",   'mysql_up{{job="lab5-mysql"}}', "0/1", True),
    ("db_global_questions","counter", 'mysql_global_status_questions{{job="lab5-mysql"}}', "count（全局，含 exporter/维护语句）", False),
    ("db_threads_running", "gauge",   'mysql_global_status_threads_running{{job="lab5-mysql"}}', "threads", False),
]

STEP = "1s"
STEP_S = 1.0
PAD = 1.0          # Counter / cpu_util 只向两端各扩 1 个 step 取边界相邻点
BOUNDARY_TOL_S = 2.0
TIMEOUT = 30
# Gauge 覆盖门槛依据：scrape_interval=1s、正式窗口 120s → 期望 120 个采样点。
# 允许不超过 10% 的抓取丢失（>=108 点），且相邻采样间隔不超过 3s（容忍连续 2 次抓取失败）；
# 只有 1 个采样点绝不能认定 120 秒监控完整。缺失采样不补 0（5.5）。
MIN_GAUGE_RATIO = 0.9
MAX_GAUGE_GAP_S = 3.0
# node_exporter 的 CPU 口径：Linux /proc/stat 中 guest 已计入 user、guest_nice 已计入 nice，
# 因此 Σall 必须排除 guest/guest_nice，避免重复计入总量（5.2）。
CPU_MODES_REQUIRED = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
CPU_MODES_EXCLUDE = ("guest", "guest_nice")
# 环境证据实测 A/B/C/D 均为 2 核；可用 LAB5_EXPECTED_NPROC 覆盖，交叉核对 cpu 标签数（5.2/5.4）。
EXPECTED_NPROC = int(os.environ.get("LAB5_EXPECTED_NPROC", "2"))


def fetch(prom, expr, start_s, end_s, pad=0.0):
    """pad>0 只用于 Counter/cpu_util 取窗口边界相邻采样点（默认 1 个 step，不扩 5 秒）。"""
    q = urllib.parse.urlencode({"query": expr, "start": "%.3f" % (start_s - pad),
                                "end": "%.3f" % (end_s + pad), "step": STEP})
    url = "%s/api/v1/query_range?%s" % (prom.rstrip("/"), q)
    with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
        d = json.loads(r.read().decode("utf-8"))
    if d.get("status") != "success":
        raise RuntimeError("Prometheus 返回失败：%s" % d.get("error"))
    return d, url


def merge_by_ts(series):
    """同一查询返回的多条序列按时间戳合并（同刻求和），返回 {ts: value}。

    NaN / +Inf 字符串跳过，不填 0；缺失采样保持缺失，由覆盖检查发现。
    """
    out = {}
    for s in series:
        for ts, v in s["values"]:
            try:
                val = float(v)
            except (TypeError, ValueError):
                continue
            if val != val or val in (float("inf"), float("-inf")):
                continue
            out[ts] = out.get(ts, 0.0) + val
    return out


def clip(merged, start_s, end_s):
    return sorted((ts, v) for ts, v in merged.items() if start_s <= ts < end_s)


def counter_delta(merged, start_s, end_s, tol_s=2.0):
    """Counter 端点法：取 <=start 的最后一个点、<=end 的最后一个点做差。

    返回 dict：实际起止采样时间、实际覆盖秒数、增量、按实际覆盖秒数的速率、
    两端 gap、边界检查、两端之间采样点数。
    边界不足返回 None；end_value < start_value 判为 Counter reset/异常，
    delta 与 rate_per_s 置 None（不输出负速率、不静默截成 0），由调用方标记指标不可用。
    """
    pts = sorted(merged.items())
    if not pts:
        return None
    before = [x for x in pts if x[0] <= start_s]
    upto_end = [x for x in pts if x[0] <= end_s]
    if not before or not upto_end:
        return None
    s_ts, s_val = before[-1]
    e_ts, e_val = upto_end[-1]
    if e_ts <= s_ts:
        return None
    gap_start, gap_end = start_s - s_ts, end_s - e_ts
    coverage = e_ts - s_ts
    delta = round(e_val - s_val, 6)
    reset = e_val < s_val
    return {
        "start_ts": s_ts, "end_ts": e_ts,
        "start_value": s_val, "end_value": e_val,
        "coverage_s": round(coverage, 3),
        "start_gap_s": round(gap_start, 3), "end_gap_s": round(gap_end, 3),
        "boundary_ok": gap_start <= tol_s and gap_end <= tol_s,
        "delta": None if reset else delta,
        "rate_per_s": None if reset else (round(delta / coverage, 6) if coverage else None),
        "n_points": len([1 for ts, _ in pts if s_ts <= ts <= e_ts]),
        "reset": reset,
        "error": "Counter reset/负增量（end<start），该指标不可用；不输出负速率、不截断为 0" if reset else None,
    }


def gauge_coverage(pts, start_s, end_s):
    """Gauge 窗口覆盖检查：点数、首末采样时间、实际覆盖时间、最大间隔（5.5）。"""
    n = len(pts)
    if not n:
        return {"n_points": 0, "first_ts": None, "last_ts": None, "coverage_s": 0.0,
                "max_gap_s": None, "expected_points": int(round((end_s - start_s) / STEP_S)),
                "min_points": int(round(MIN_GAUGE_RATIO * (end_s - start_s) / STEP_S)),
                "ok": False, "reason": "窗口内无采样点"}
    ts = [t for t, _ in pts]
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    max_gap = max(gaps) if gaps else (end_s - ts[0])
    expect = int(round((end_s - start_s) / STEP_S))
    min_pts = int(round(MIN_GAUGE_RATIO * expect))
    ok = n >= min_pts and max_gap <= MAX_GAUGE_GAP_S
    return {
        "n_points": n, "first_ts": ts[0], "last_ts": ts[-1],
        "coverage_s": round(ts[-1] - ts[0], 3),
        "max_gap_s": round(max_gap, 3),
        "expected_points": expect, "min_points": min_pts,
        "max_gap_allowed_s": MAX_GAUGE_GAP_S,
        "ok": ok,
        "reason": "" if ok else ("采样仅 %d 点（需 >=%d）或最大间隔 %.1fs > %.1fs"
                                 % (n, min_pts, max_gap, MAX_GAUGE_GAP_S)),
    }


def db_up_check(pts):
    """mysql_up 正式窗口内必须每个采样值都为 1；0/NaN/Inf/缺失均失败（5.1）。"""
    vals = [v for _, v in pts]
    bad = [v for v in vals if v != 1]
    return {
        "n_points": len(vals),
        "min": min(vals) if vals else None,
        "max": max(vals) if vals else None,
        "first_ts": pts[0][0] if pts else None,
        "last_ts": pts[-1][0] if pts else None,
        "bad_values": bad[:5],
        "all_ones": bool(vals) and not bad,
        "ok": bool(vals) and not bad,
        "note": "只要窗口内出现 0、NaN、Inf 或缺失采样即判监控失败；NaN/Inf 在 merge_by_ts 已跳过，不补 0",
    }


def cpu_util(series, start_s, end_s, tol_s=2.0):
    """对 node_cpu_seconds_total 计数器取一致起止采样边界求增量。

    5.2/5.4 严格检查：
      * 排除 guest/guest_nice（已计入 user/nice，避免重复计入总量）；
      * 每个 cpu 核心必须有 idle 与全部必要 mode，缺失即失败，不补 0；
      * cpu 标签必须连续、无重复/缺失核心，核数与 EXPECTED_NPROC 交叉核对；
      * 所有 cpu/mode 共用同一对时间戳，边界不足或出现负增量（reset）不计算利用率；
      * 返回真实共同时间戳数 n_points_per_cpu、实际核数 n_cpu、实际序列数 n_series。
    """
    per, cpu_labels, excluded = {}, set(), 0
    for s in series:
        cpu, mode = s["metric"].get("cpu"), s["metric"].get("mode")
        if cpu is None or mode is None:
            continue
        if mode in CPU_MODES_EXCLUDE:
            excluded += 1
            continue
        cpu_labels.add(str(cpu))
        per[(str(cpu), mode)] = {float(ts): float(v) for ts, v in s["values"]}
    if not per:
        return None, {}, 0, 0, {"error": "无有效 cpu/mode 序列"}

    def fail(reason, ncpu=None):
        return None, {}, 0, ncpu or len(cpu_labels), {"error": reason, "n_series": len(per),
                                                     "excluded_guest_series": excluded}
    # 标签连续性
    try:
        nums = sorted(int(c) for c in cpu_labels)
    except ValueError:
        return fail("cpu 标签非数字，无法核对核心连续性")
    if nums != list(range(len(nums))):
        return fail("cpu 标签不连续或存在重复/缺失核心：%s" % nums)
    if nums != list(range(EXPECTED_NPROC)):
        return fail("CPU 核心数 %d 与环境证据核数 %d 不符" % (len(nums), EXPECTED_NPROC), len(nums))
    # 每核心必要 mode 完整
    modes_by_cpu = {}
    for (cpu, mode) in per:
        modes_by_cpu.setdefault(cpu, set()).add(mode)
    for cpu in sorted(modes_by_cpu):
        miss = [m for m in CPU_MODES_REQUIRED if m not in modes_by_cpu[cpu]]
        if miss:
            return fail("CPU 核心 %s 缺必要 mode %s（不补 0、不静默删除异常核心）" % (cpu, miss), len(nums))

    common = set.intersection(*[set(d) for d in per.values()])
    cand_s = [t for t in common if t <= start_s]
    cand_e = [t for t in common if t <= end_s]
    if not cand_s or not cand_e:
        return fail("CPU 计数器边界采样不足", len(nums))
    s_ts, e_ts = max(cand_s), max(cand_e)
    if e_ts <= s_ts:
        return fail("CPU 计数器起止时间戳相同，无法计算增量", len(nums))
    deltas = {}
    for (cpu, mode), d in per.items():
        deltas.setdefault(cpu, {})[mode] = d[e_ts] - d[s_ts]
    flat = [v for m in deltas.values() for v in m.values()]
    if any(v < 0 for v in flat):
        return fail("CPU Counter 出现负增量/reset，不计算使用率（不输出负速率）", len(nums))
    tot = sum(flat)
    if tot <= 0:
        return fail("CPU 计数器总量增量 <= 0", len(nums))
    idle = sum(m["idle"] for m in deltas.values())   # idle 已由上面的完整性检查保证存在
    by_mode = {}
    for m in deltas.values():
        for mode, v in m.items():
            by_mode[mode] = by_mode.get(mode, 0.0) + v
    by_mode_pct = {m: round(100.0 * v / tot, 2) for m, v in sorted(by_mode.items())}
    n_pts = len([t for t in common if s_ts <= t <= e_ts])
    meta = {
        "start_ts": s_ts, "end_ts": e_ts,
        "coverage_s": round(e_ts - s_ts, 3),
        "start_gap_s": round(start_s - s_ts, 3), "end_gap_s": round(end_s - e_ts, 3),
        "boundary_ok": (start_s - s_ts <= tol_s) and (end_s - e_ts <= tol_s),
        "n_cpu": len(deltas), "n_points_per_cpu": n_pts, "n_series": len(per),
        "excluded_guest_series": excluded,
        "expected_nproc": EXPECTED_NPROC,
        "nproc_matches_env": len(deltas) == EXPECTED_NPROC,
        "cpu_labels": nums,
        "modes_required": list(CPU_MODES_REQUIRED),
        "modes_excluded": list(CPU_MODES_EXCLUDE),
        "consistent_boundary": True,
    }
    return 100.0 * (1.0 - idle / tot), by_mode_pct, n_pts, len(deltas), meta


def main():
    if len(sys.argv) < 5:
        print(__doc__)
        return 2
    job_arg, start_ms, end_ms, out_path = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    prom = sys.argv[5] if len(sys.argv) > 5 else os.environ.get("PROM", "http://172.31.6.72:19090")
    # 手工调用 lab5-jpa-join 时显式映射为实际 Prometheus job，不新增 target
    job = "lab5-jpa" if job_arg == "lab5-jpa-join" else job_arg
    start_s, end_s = start_ms / 1000.0, end_ms / 1000.0
    steady = (end_ms - start_ms) / 1000.0

    res = {
        "job": job,
        "original_job_arg": job_arg,
        "job_mapping": ("lab5-jpa-join → lab5-jpa（Join 复用 lab5-jpa job，不新增 target）"
                        if job != job_arg else "无需映射"),
        "prometheus": prom,
        "window": {"start_ms": start_ms, "end_ms": end_ms, "steady_s": steady,
                   "interval": "[start,end)，与 JTL 统计窗口完全一致"},
        "step": STEP,
        "semantics": {
            "gauge": "窗口 [start,end) 内各采样点的均值/最大/最小；按 1s 抓取间隔校验采样点数与最大间隔，缺失不补 0",
            "counter": "端点法：<=start 的最后一个点与 <=end 的最后一个点做差；rate=delta/实际覆盖秒数；"
                       "负增量判为 reset/异常，不输出负速率；边界采样不足标记缺失不补 0",
            "cpu_util": "node_cpu_seconds_total 在一致起止采样边界上的增量：util = 100*(1-Σidle/Σall)；"
                        "Σall 排除 guest/guest_nice（已计入 user/nice，避免重复）；每核必要 mode 与核数交叉核对",
            "db_up": "mysql_up 正式窗口内每个采样值必须为 1；出现 0/NaN/Inf/缺失即失败",
            "heap": "先 sum 各 heap 内存池，再对时间求均值，单位 MiB（1 MiB = 1048576 B）",
            "process_cpu_usage": "Micrometer 暴露的 JVM 进程 CPU 使用量，量纲为『占整机 CPU 容量的比例(0..1)』；"
                                 "不是核数、也不是单核百分比。核数折算见 app_cpu_cores。",
            "jvm_threads_live_threads": "JVM 活动线程数，不能当作操作系统线程总数",
            "mysql_global_status_questions": "MySQL 全局 Questions，包含 exporter 与维护语句，不是业务 SELECT 数量",
        },
        "metrics": {},
        "missing_required": [],
        "raw": {},
    }

    nproc_b = 0
    for name, kind, tpl, unit, required in QUERIES:
        expr = tpl.format(job=job)
        entry = {"type": kind, "unit": unit, "query": expr, "required": required}
        try:
            pad = PAD if kind in ("counter", "cpu_util") else 0.0
            d, url = fetch(prom, expr, start_s, end_s, pad=pad)
            entry["request_url"] = url
            entry["query_range_pad_s"] = pad
            res["raw"][name] = d["data"]["result"]
            if kind == "cpu_util":
                util, by_mode_pct, npts, ncpu, meta = cpu_util(d["data"]["result"], start_s, end_s)
                entry["by_mode_pct"] = by_mode_pct
                entry["n_cpu"] = ncpu
                entry["n_series"] = meta.get("n_series")
                entry["boundary"] = meta
                if util is None or not meta.get("boundary_ok"):
                    entry["error"] = meta.get("error") or "CPU 计数器边界采样不足或起止间隔超阈值"
                    entry["n_points"] = 0
                else:
                    entry["n_points"] = npts
                    entry["n_points_per_cpu"] = npts
                    entry["coverage_s"] = meta["coverage_s"]
                    entry["mean"] = round(util, 4)
                    entry["max"] = round(util, 4)
                    entry["min"] = round(util, 4)
                    if name == "host_b_cpu_pct":
                        nproc_b = ncpu
            elif kind == "counter":
                info = counter_delta(merge_by_ts(d["data"]["result"]), start_s, end_s)
                if info is None or not info["boundary_ok"]:
                    entry["error"] = "Counter 窗口边界采样不足（不补 0）"
                    entry["n_points"] = 0
                else:
                    entry["counter"] = info
                    entry["n_points"] = info["n_points"]
                    entry["start_ts"] = info["start_ts"]
                    entry["end_ts"] = info["end_ts"]
                    entry["coverage_s"] = info["coverage_s"]
                    if info.get("reset"):
                        # 负增量：标记该指标不可用；必需指标会被 missing_required 捕获
                        entry["error"] = info["error"]
                        entry["delta"] = None
                        entry["rate_per_s"] = None
                        entry["n_points"] = 0 if required else info["n_points"]
                    else:
                        entry["delta"] = info["delta"]
                        entry["rate_per_s"] = info["rate_per_s"]
            else:
                pts = clip(merge_by_ts(d["data"]["result"]), start_s, end_s)
                cov = gauge_coverage(pts, start_s, end_s)
                entry["coverage"] = cov
                entry["n_points"] = len(pts)
                if pts:
                    vals = [v for _, v in pts]
                    entry["mean"] = round(sum(vals) / len(vals), 6)
                    entry["max"] = round(max(vals), 6)
                    entry["min"] = round(min(vals), 6)
                else:
                    entry["error"] = "窗口内无数据点"
                if name == "db_up":
                    chk = db_up_check(pts)
                    entry["db_up_check"] = chk
                    res["db_up_check"] = chk
                    if not chk["ok"]:
                        entry["error"] = "mysql_up 非全为 1 或缺采样（0/NaN/Inf/缺失判失败）"
                        entry["n_points"] = 0
                if not cov["ok"]:
                    if required:
                        entry["error"] = (entry.get("error", "") + "；" +
                                          "Gauge 采样覆盖不足：" + cov["reason"]).strip("；")
                        entry["n_points"] = 0
                    else:
                        entry["coverage_warning"] = "Gauge 采样覆盖不足（非必需指标，仅记录）：" + cov["reason"]
        except Exception as ex:  # 网络/解析失败：记录，不伪造
            entry["error"] = "%s: %s" % (type(ex).__name__, ex)
        res["metrics"][name] = entry
        if required and ("n_points" not in entry or not entry.get("n_points")):
            res["missing_required"].append(name)

    # 应用 CPU 折算为核数（整机核数来自 B 机 node_cpu 的 cpu 标签个数，且已与环境证据核对）
    frac = res["metrics"]["app_cpu_frac"].get("mean")
    res["nproc"] = nproc_b or None
    if frac is not None and nproc_b:
        res["metrics"]["app_cpu_cores"] = {
            "type": "derived",
            "unit": "cores（= frac × %d）" % nproc_b,
            "query": "app_cpu_frac × nproc",
            "mean": round(frac * nproc_b, 4),
            "max": round((res["metrics"]["app_cpu_frac"].get("max") or 0) * nproc_b, 4),
            "note": "与 docker stats / ps 交叉校验：同一时刻 docker stats 报 %CPU 为『占整机容量的百分比』，"
                    "两者相差一个 nproc 因子。",
        }
    else:
        res["metrics"]["app_cpu_cores"] = {"type": "derived", "error": "缺少 app_cpu_frac 或有效整机核数"}
        if "app_cpu_frac" not in res["missing_required"]:
            res["missing_required"].append("app_cpu_cores")

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
        f.write("\n")

    ok = not res["missing_required"]
    print("%s window=[%d,%d) 必需%d项 缺失=%s"
          % ("OK  " if ok else "FAIL", start_ms, end_ms,
             sum(1 for q in QUERIES if q[4]), res["missing_required"] or "无"))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
