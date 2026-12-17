#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并两轮（依次运行，各只启一个应用）SQL 证据，并逐项给出一致性断言。

两轮产物来自 sql_evidence.py <out> <jpa_base> <flux_base> jpa / flux，
本脚本不删改原始两轮文件，只生成合并结果；缺少任一版本即报错，不编造。

用法：
  python sql_merge.py <jpa.json> <flux.json> <out.json>
"""
import json
import sys


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    ja, fb, out = sys.argv[1], sys.argv[2], sys.argv[3]
    a, b = load(ja), load(fb)
    if a.get("versions_captured") != ["jpa"] or b.get("versions_captured") != ["flux"]:
        print("ERROR: 两轮必须分别只抓 jpa 与 flux：", a.get("versions_captured"), b.get("versions_captured"))
        return 1
    bmap = {c["case"]: c for c in b["cases"]}
    cases = []
    for ca in a["cases"]:
        cb = bmap.get(ca["case"])
        if cb is None:
            print("ERROR: flux 轮缺用例", ca["case"])
            return 1
        versions = {"jpa": ca["versions"]["jpa"], "flux": cb["versions"]["flux"]}
        x, y = versions["jpa"], versions["flux"]
        case = {"case": ca["case"], "product_id": ca["product_id"],
                "depart_id": ca["depart_id"], "desc": ca["desc"], "versions": versions}
        if "error" in x or "error" in y:
            case["error"] = x.get("error") or y.get("error")
        else:
            case["same_select_count"] = x["business_select"] == y["business_select"]
            case["same_status"] = x["http_status"] == y["http_status"]
            case["same_errno"] = x["errno"] == y["errno"]
            sa = [s["argument"] for s in x["statements"] if s["kind"] == "business_select"]
            sb = [s["argument"] for s in y["statements"] if s["kind"] == "business_select"]
            case["same_select_text"] = sa == sb
            case["jpa_select"] = x["business_select"]
            case["flux_select"] = y["business_select"]
        cases.append(case)

    doc = {
        "jpa_base": a["jpa_base"], "flux_base": b["flux_base"],
        "captured_at": [a["captured_at"], b["captured_at"]],
        "protocol": "两版本严格依次运行：jpa 轮只启 lab5-jpa，flux 轮只启 lab5-flux，每轮 6 个用例",
        "method": a["method"], "cases": cases,
        "summary": {
            "cases": len(cases),
            "same_select_count": sum(1 for c in cases if c.get("same_select_count") is True),
            "same_select_text": sum(1 for c in cases if c.get("same_select_text") is True),
            "same_status": sum(1 for c in cases if c.get("same_status") is True),
            "same_errno": sum(1 for c in cases if c.get("same_errno") is True),
            "errors": sum(1 for c in cases if "error" in c),
        },
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print("written", out, doc["summary"])
    for c in cases:
        print("  %-18s jpa_select=%s flux_select=%s same_text=%s status=%s/%s errno=%s/%s" % (
            c["case"], c.get("jpa_select"), c.get("flux_select"), c.get("same_select_text"),
            c["versions"]["jpa"].get("http_status"), c["versions"]["flux"].get("http_status"),
            c["versions"]["jpa"].get("errno"), c["versions"]["flux"].get("errno")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
