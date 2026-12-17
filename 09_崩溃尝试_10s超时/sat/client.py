#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight asyncio load client for the Lab5 crash attempt.

Derived tool (NOT JMeter): the 2 vCPU / 1.7GB load generator A cannot host
JMeter threads beyond ~4500 because JMeter needs ~70KB Java heap per thread.
This client uses one asyncio task per in-flight request (keep-alive HTTP/1.1),
so 16k+ concurrent connections fit in a few hundred MB.

Workload mirrors 03_JMeter/ReadProduct.jmx:
  GET /products/{id}  (ids/shop_ids cycled from product_pairs.csv)
  Content-Type: application/json;charset=UTF-8
  Authorization: {"id":2,"name":"admin2","departId":<shop_id>}
  HTTP/1.1 keep-alive, response timeout 10s, connect timeout 5s

Outputs (in --out-dir):
  <tag>.samples.csv : ts_ms,elapsed_ms,code   (flushed each second)
  <tag>.seconds.csv : sec,ok,err,read_timeout,connect_err,other_err
"""
import argparse
import asyncio
import csv
import os
import sys
import time


def load_pairs(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        h = next(r)
        i_shop, i_id = h.index("shop_id"), h.index("id")
        for row in r:
            if len(row) > max(i_shop, i_id):
                rows.append((row[i_shop].strip(), row[i_id].strip()))
    if not rows:
        raise SystemExit("no pairs in %s" % path)
    return rows


async def read_response(reader):
    status_line = await reader.readline()
    if not status_line:
        raise ConnectionError("eof_before_status")
    parts = status_line.decode("latin1").split(" ", 2)
    code = parts[1] if len(parts) > 1 else "000"
    clen = 0
    chunked = False
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        k, _, v = line.decode("latin1").partition(":")
        k = k.strip().lower()
        v = v.strip()
        if k == "content-length":
            try:
                clen = int(v)
            except ValueError:
                pass
        elif k == "transfer-encoding" and "chunked" in v.lower():
            chunked = True
    if chunked:
        body = b""
        while True:
            sz_line = await reader.readline()
            if not sz_line:
                raise ConnectionError("eof_in_chunked")
            sz = int(sz_line.split(b";")[0].strip(), 16)
            if sz == 0:
                await reader.readline()
                break
            body += await reader.readexactly(sz)
            await reader.readexactly(2)
    else:
        body = await reader.readexactly(clen) if clen > 0 else b""
    return code, body


async def run(a):
    pairs = load_pairs(a.csv)
    os.makedirs(a.out_dir, exist_ok=True)
    sample_f = open(os.path.join(a.out_dir, a.tag + ".samples.csv"), "a", buffering=1)
    sec_f = open(os.path.join(a.out_dir, a.tag + ".seconds.csv"), "a", buffering=1)
    if sample_f.tell() == 0:
        sample_f.write("ts_ms,elapsed_ms,code\n")
    if sec_f.tell() == 0:
        sec_f.write("sec,ok,err,read_timeout,connect_err,other_err\n")

    buf = []
    buckets = {}
    t_start = time.time()
    end = t_start + a.duration

    def record(ts, el, code, kind):
        buf.append((int(ts * 1000), int(el * 1000), code))
        sec = int(ts - t_start)
        b = buckets.setdefault(sec, [0, 0, 0, 0, 0])
        if kind == "ok":
            b[0] += 1
        else:
            b[1] += 1
            if kind == "read_timeout":
                b[2] += 1
            elif kind == "connect":
                b[3] += 1
            else:
                b[4] += 1

    async def worker(idx):
        delay = a.ramp * idx / max(1, a.conns)
        if delay > 0:
            await asyncio.sleep(delay)
        writer = None
        reader = None
        pi = idx
        retried = 0
        while True:
            now = time.time()
            if now >= end:
                break
            reused = writer is not None
            if writer is None:
                t0 = time.time()
                try:
                    reader, writer = await asyncio.wait_for(
                        asyncio.open_connection(a.host, a.port), a.connect_timeout)
                except Exception:
                    record(time.time(), time.time() - t0, "CONNECT_FAIL", "connect")
                    await asyncio.sleep(0.05)
                    continue
            shop_id, pid = pairs[pi % len(pairs)]
            pi += 1
            req = (
                "GET /products/%s HTTP/1.1\r\nHost: %s:%d\r\n"
                'Content-Type: application/json;charset=UTF-8\r\n'
                'Authorization: {"id":2,"name":"admin2","departId":%s}\r\n'
                "Connection: keep-alive\r\n\r\n"
            ) % (pid, a.host, a.port, shop_id)
            t0 = time.time()
            try:
                writer.write(req.encode())
                await asyncio.wait_for(writer.drain(), a.timeout)
                code, body = await asyncio.wait_for(read_response(reader), a.timeout)
                el = time.time() - t0
                if code == "200" and b'"errno":0' in body:
                    record(time.time(), el, "200", "ok")
                elif code == "200":
                    record(time.time(), el, "200_BADBODY", "other")
                else:
                    record(time.time(), el, code, "other")
            except asyncio.TimeoutError:
                record(time.time(), time.time() - t0, "READ_TIMEOUT", "read_timeout")
                try:
                    writer.close()
                except Exception:
                    pass
                writer = None
                reader = None
                continue
            except asyncio.CancelledError:
                raise
            except Exception as e:
                try:
                    writer.close()
                except Exception:
                    pass
                writer = None
                reader = None
                # stale keep-alive (server closed idle connection, e.g. Tomcat maxKeepAliveRequests=100):
                # resend once/twice on a fresh connection like HttpClient does, not counted as error
                if reused and retried < 2 and time.time() < end:
                    retried += 1
                    continue
                record(time.time(), time.time() - t0, type(e).__name__, "other")
                await asyncio.sleep(0.01)
                continue
            else:
                retried = 0
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass

    tasks = [asyncio.create_task(worker(i)) for i in range(a.conns)]

    async def flusher():
        while True:
            await asyncio.sleep(1.0)
            if buf:
                sample_f.write("".join("%d,%d,%s\n" % (ts, el, code) for ts, el, code in buf))
                buf.clear()
            cur = int(time.time() - t_start)
            for sec in sorted(list(buckets.keys())):
                if sec < cur:
                    b = buckets.pop(sec)
                    sec_f.write("%d,%d,%d,%d,%d,%d\n" % (sec, b[0], b[1], b[2], b[3], b[4]))

    fl = asyncio.create_task(flusher())
    await asyncio.gather(*tasks)
    fl.cancel()
    # final flush
    if buf:
        sample_f.write("".join("%d,%d,%s\n" % (ts, el, code) for ts, el, code in buf))
        buf.clear()
    for sec in sorted(buckets.keys()):
        b = buckets[sec]
        sec_f.write("%d,%d,%d,%d,%d,%d\n" % (sec, b[0], b[1], b[2], b[3], b[4]))
    sample_f.close()
    sec_f.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="172.31.9.91")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--conns", type=int, required=True)
    ap.add_argument("--ramp", type=float, required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--connect-timeout", type=float, default=5.0)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--tag", default="shard0")
    a = ap.parse_args()
    asyncio.run(run(a))


if __name__ == "__main__":
    main()
