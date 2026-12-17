#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Crash-attempt tier driver (derived protocol) running on load generator A.

Runs N shards of client.py against lab5-jpa / lab5-flux on B, polls
/actuator/health every 2s, scrapes B's actuator/prometheus every 5s via ssh,
and records container state / OOM evidence even if things die.

usage: sat_tier.py --ver jpa --conns 16000 --ramp 30 --total 150 --timeout 10 --run-id rYYYYMMDD_HHMM
"""
import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

B_HOST = os.environ.get("B", "172.31.9.91")
KEY = os.environ.get("KEY", "/root/.ssh/id_b2b")
BASE = os.environ.get("BASE", "/root/bench_crash")
CLIENT = os.path.join(BASE, "sat", "client.py")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ssh_b(cmd, timeout=10):
    try:
        r = subprocess.run(
            ["ssh", "-i", KEY, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
             "-o", "ConnectTimeout=8", "root@" + B_HOST, cmd],
            capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "ssh timeout: " + cmd


def http_get(url, timeout=3.0):
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            resp.read()
            return resp.status, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, time.time() - t0
    except Exception:
        return 0, time.time() - t0


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = max(0, min(len(sorted_vals) - 1, math.ceil(p / 100.0 * len(sorted_vals)) - 1))
    return sorted_vals[k]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ver", choices=["jpa", "flux"], required=True)
    ap.add_argument("--conns", type=int, required=True)
    ap.add_argument("--ramp", type=float, default=30.0)
    ap.add_argument("--total", type=float, default=150.0)
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--shards", type=int, default=4)
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()
    port = a.port or (8081 if a.ver == "jpa" else 8082)
    target = "lab5-" + a.ver
    out = os.path.join(BASE, "results", a.run_id)
    os.makedirs(out, exist_ok=True)
    health_csv = os.path.join(out, "%s_%d_health.csv" % (a.ver, a.conns))
    bmon_csv = os.path.join(out, "%s_%d_b_metrics.csv" % (a.ver, a.conns))
    ev_txt = os.path.join(out, "%s_%d.crash_evidence.txt" % (a.ver, a.conns))
    meta_json = os.path.join(out, "%s_%d.meta.json" % (a.ver, a.conns))
    stat_json = os.path.join(out, "%s_%d.stat.json" % (a.ver, a.conns))
    log_path = os.path.join(out, "%s_%d_driver.log" % (a.ver, a.conns))

    def log(msg):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
        print(line, flush=True)
        with open(log_path, "a") as f:
            f.write(line + "\n")

    log("=== SAT tier %s conns=%d run=%s ramp=%ss total=%ss timeout=%ss shards=%d ===" % (
        a.ver, a.conns, a.run_id, a.ramp, a.total, a.timeout, a.shards))

    # 0. guard: target exists, port binding matches, only target running, health OK
    rc, tinfo = ssh_b("docker inspect %s --format '{{.State.Status}}|{{json .HostConfig.PortBindings}}'" % target)
    if rc != 0:
        log("!! target %s inspect failed: %s" % (target, tinfo[:200]))
        sys.exit(10)
    tstate, _, ports = tinfo.strip().partition("|")
    if ('"HostPort":"%d"' % port) not in ports:
        log("!! port mismatch for %s: %s" % (target, ports[:200]))
        sys.exit(10)
    rc, running = ssh_b("docker ps --format '{{.Names}}' | tr '\\n' ' '")
    running = running.strip()
    if running != target:
        log("!! only %s may run, actual=[%s]" % (target, running))
        sys.exit(12)
    log("running=[%s] state=%s" % (running, tstate))
    code, _ = http_get("http://%s:%d/actuator/health" % (B_HOST, port), 5)
    if code != 200:
        log("!! health check failed before tier: %s" % code)
        sys.exit(13)
    log("health OK")

    stop = threading.Event()

    def health_poller():
        with open(health_csv, "w", buffering=1) as f:
            f.write("ts_ms,http_code,time_total\n")
            while not stop.is_set():
                c, tt = http_get("http://%s:%d/actuator/health" % (B_HOST, port), 3.0)
                f.write("%d,%d,%.4f\n" % (int(time.time() * 1000), c or 0, tt))
                time.sleep(2)

    bmon_grep = ("grep -E '^(tomcat_connections_current_connections|tomcat_threads_busy_threads|"
                 "tomcat_threads_current_threads|jvm_memory_used_bytes|jvm_gc_pause_seconds_count|"
                 "jvm_gc_pause_seconds_sum|process_cpu_usage|system_cpu_usage|http_server_requests_seconds_count)'")

    def b_monitor():
        with open(bmon_csv, "w", buffering=1) as f:
            f.write("ts_ms,raw\n")
            while not stop.is_set():
                rc, o = ssh_b("curl -s -m 3 http://127.0.0.1:%d/actuator/prometheus | %s | head -40" % (port, bmon_grep), 10)
                ts = int(time.time() * 1000)
                for line in o.splitlines():
                    if line.strip():
                        f.write("%d,%s\n" % (ts, line.strip().replace(",", ";")))
                time.sleep(5)

    th_h = threading.Thread(target=health_poller, daemon=True)
    th_b = threading.Thread(target=b_monitor, daemon=True)
    th_h.start()
    th_b.start()

    # 1. launch shards
    per = a.conns // a.shards
    conns_list = [per] * a.shards
    conns_list[-1] += a.conns - per * a.shards
    procs = []
    t_launch = time.time()
    for s in range(a.shards):
        cmd = [sys.executable, CLIENT, "--host", B_HOST, "--port", str(port),
               "--conns", str(conns_list[s]), "--ramp", str(a.ramp), "--duration", str(a.total),
               "--timeout", str(a.timeout), "--csv", os.path.join(BASE, "product_pairs.csv"),
               "--out-dir", out, "--tag", "shard%d" % s]
        procs.append(subprocess.Popen(cmd))
    log("launched %d shards conns=%s at %.3f" % (a.shards, conns_list, t_launch))

    rcs = []
    for p in procs:
        rcs.append(p.wait())
    t_end = time.time()
    stop.set()
    th_h.join(timeout=10)
    th_b.join(timeout=15)
    log("shards done rcs=%s elapsed=%.1fs" % (rcs, t_end - t_launch))

    # 2. evidence snapshot
    ev = []
    ev.append("## finished_at=%s exit_codes=%s elapsed_s=%.1f" % (time.ctime(), rcs, t_end - t_launch))
    c, tt = http_get("http://%s:%d/actuator/health" % (B_HOST, port), 5)
    ev.append("## health_after http_code=%d time_total=%.3f" % (c, tt))
    for label, cmd in [
        ("b_containers", "docker ps -a --format '{{.Names}} | {{.Status}}'"),
        ("target_inspect", "docker inspect %s --format 'Status={{.State.Status}} OOMKilled={{.State.OOMKilled}} ExitCode={{.State.ExitCode}} RestartCount={{.RestartCount}} StartedAt={{.State.StartedAt}} FinishedAt={{.State.FinishedAt}}'" % target),
        ("b_free", "free -m | head -3"),
        ("b_dmesg_oom", "dmesg -T 2>/dev/null | grep -iE 'oom|killed process|out of memory' | tail -10"),
        ("target_log_tail", "docker logs --tail 25 %s 2>&1 | cut -c1-300" % target),
    ]:
        rc, o = ssh_b(cmd, 15)
        ev.append("## " + label)
        ev.append(o.strip()[:4000])
    with open(ev_txt, "w") as f:
        f.write("\n".join(ev) + "\n")

    # 3. stats over window [t_launch+ramp, t_launch+total]
    win_s = int((t_launch + a.ramp) * 1000)
    win_e = int((t_launch + a.total) * 1000)
    steady = a.total - a.ramp
    elapsed = []
    codes = {}
    n_all = 0
    first_ts = None
    last_ts = None
    for s in range(a.shards):
        sp = os.path.join(out, "shard%d.samples.csv" % s)
        if not os.path.isfile(sp):
            continue
        with open(sp, newline="") as f:
            r = csv.reader(f)
            next(r, None)
            for row in r:
                if len(row) < 3:
                    continue
                try:
                    ts = int(row[0])
                    el = int(row[1])
                except ValueError:
                    continue
                code = row[2]
                n_all += 1
                if first_ts is None or ts < first_ts:
                    first_ts = ts
                if last_ts is None or ts > last_ts:
                    last_ts = ts
                if win_s <= ts < win_e:
                    codes[code] = codes.get(code, 0) + 1
                    if code == "200":
                        elapsed.append(el)
    ok_n = sum(v for k, v in codes.items() if k == "200")
    err_n = sum(v for k, v in codes.items() if k != "200")
    tot = ok_n + err_n
    elapsed.sort()
    stat = {
        "run_id": a.run_id, "version": a.ver, "threads_target": a.conns,
        "tool": "asyncio sat client v1 (derived, not JMeter)",
        "window": {"start_ms": win_s, "end_ms": win_e, "steady_duration_s": steady},
        "samples_total": n_all, "samples_in_window": tot,
        "throughput_rps": round(ok_n / steady, 2),
        "avg_ms": round(sum(elapsed) / len(elapsed), 2) if elapsed else None,
        "p50_ms": pct(elapsed, 50), "p95_ms": pct(elapsed, 95), "p99_ms": pct(elapsed, 99),
        "max_ms": elapsed[-1] if elapsed else None,
        "errors": err_n, "error_rate_pct": round(100.0 * err_n / max(1, tot), 2),
        "response_codes": codes,
        "first_sample_ms": first_ts, "last_sample_ms": last_ts,
        "health_polls": sum(1 for _ in open(health_csv)) - 1 if os.path.isfile(health_csv) else 0,
        "health_non200": sum(1 for i, l in enumerate(open(health_csv)) if i > 0 and ",200," not in l) if os.path.isfile(health_csv) else 0,
    }
    with open(stat_json, "w") as f:
        json.dump(stat, f, ensure_ascii=False, indent=2)

    meta = {
        "run_id": a.run_id, "version": a.ver, "conns": a.conns, "shards": conns_list,
        "ramp_s": a.ramp, "total_s": a.total, "response_timeout_s": a.timeout,
        "connect_timeout_s": 5.0, "protocol_standard": False,
        "protocol_note": "derived: asyncio client (not JMeter); response_timeout 10s; ramp %ss total %ss" % (a.ramp, a.total),
        "client_sha256": sha256_file(CLIENT), "driver_sha256": sha256_file(os.path.abspath(__file__)),
        "csv_sha256": sha256_file(os.path.join(BASE, "product_pairs.csv")),
        "t_launch_epoch": t_launch, "t_end_epoch": t_end,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    with open(meta_json, "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print("SAT_RESULT ver=%s conns=%d samples=%d ok=%d err=%d err_rate=%.2f%% thr=%.2f avg=%s p95=%s p99=%s max=%s health_non200=%d/%d codes=%s" % (
        a.ver, a.conns, tot, ok_n, err_n, stat["error_rate_pct"], stat["throughput_rps"],
        stat["avg_ms"], stat["p95_ms"], stat["p99_ms"], stat["max_ms"],
        stat["health_non200"], stat["health_polls"], json.dumps(codes)))
    print("stat=%s evidence=%s" % (stat_json, ev_txt))


if __name__ == "__main__":
    main()
