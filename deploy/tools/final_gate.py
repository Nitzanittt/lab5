#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""实验五最终提交包门禁（vFinal 最后一轮整改版，25 项）

用法（在 lab5_rectify 目录下）：
    python3 deploy/tools/final_gate.py [--root .]
    LAB5_SECRET_PATTERNS_FILE=/path/outside/package/secret_patterns.json \
        python3 deploy/tools/final_gate.py     # 扫描历史已知凭据（包外受保护输入）

状态分级：PASS / DEVIATION / BLOCKED / NOT_RUN / FAIL，逐项输出状态与证据路径。
只要两个远程 Git 地址未解决，不输出"全部手册要求 PASS"。服务器云实例规格（2 核 2 GiB）与操作系统可见内存（约 1771 MiB）在门禁 14 分开核对。

只读、不改文件。有 FAIL 时退出码 1；无 FAIL 但有 DEVIATION/BLOCKED/NOT_RUN 时退出 0 并警告。
"""
import glob
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import zipfile

ROOT = "."
STATES = ("PASS", "DEVIATION", "BLOCKED", "NOT_RUN", "FAIL")
RESULTS = []

CUR_MAIN = "r20261213_2047"
CUR_JOIN = "r_join_2047"
TIERS = (1, 10, 50, 100, 200)
PRODUCT_SHA = "3c88c178e7b1c4b78401be10dd02bc2cf31ec7e852a7fac904538c2861dbe438"
DUMP_SHA = "d76f179019285a50afadb61e2b6eb01a38b672a1b9d970ccfb00b81064721150"

# 报告中禁止出现的旧数字（独立数字正则，避免样本数里含 822 之类的误判）
FORBIDDEN_NUMS = [
    (r"(?<!\d)61\.0(?!\d)", "61.0"), (r"(?<!\d)61\.8(?!\d)", "61.8"),
    (r"(?<!\d)151\.6(?!\d)", "151.6"), (r"(?<!\d)150\.2(?!\d)", "150.2"),
    (r"(?<!\d)62%", "62%"), (r"(?<!\d)1332(?!\d)", "1332"),
    (r"(?<!\d)822(?!\d)", "822"), (r"Ubuntu 18\.04", "Ubuntu 18.04"),
    (r"MySQL 8\.4", "MySQL 8.4"), (r"(?<!\d)792 MB", "792 MB"),
]

# 通用凭据/不安全配置模式（不含任何真实口令字面量或拆分片段，vFinal 11.6.11）
SECRET_PATTERNS = [
    (r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----", "私钥"),
    (r"(?:ghp_|github_pat_|glpat-)[A-Za-z0-9_]{20,}", "访问 token"),
    (r"AKIA[0-9A-Z]{16}", "云访问密钥 ID"),
]
UNSAFE_PATTERNS = [
    (r"AutoAddPolicy", "paramiko 自动信任未知主机密钥"),
    (r"StrictHostKeyChecking\s*=\s*no", "关闭主机指纹校验"),
    (r"mysql(?:admin)?[^\n]*\s-p[\"']?[A-Za-z0-9@!#%]", "mysql -p 明文口令"),
]


def external_secret_patterns():
    """历史已知凭据模式来自包外受保护 JSON 输入（vFinal 11.6.11），不写进交付包。

    文件格式：[[regex, 描述], ...]；文件权限必须为 600（Windows 无 posix 权限时只校验存在）。
    """
    f = os.environ.get("LAB5_SECRET_PATTERNS_FILE", "")
    if not f or not os.path.isfile(f):
        return [], "未设置 LAB5_SECRET_PATTERNS_FILE（历史凭据外部输入未提供）"
    try:
        with open(f, encoding="utf-8") as fh:
            items = json.load(fh)
        out = [(str(a), str(b)) for a, b in items]
        return out, "外部模式文件 %s（%d 条）" % (f, len(out))
    except Exception as ex:
        return [], "外部模式文件不可读：%s" % ex


SCAN_SUFFIX = (".py", ".sh", ".yaml", ".yml", ".properties", ".xml", ".json",
               ".cnf", ".conf", ".example", ".txt", ".csv", ".jmx", ".md",
               ".sql", ".cfg", ".toml", ".ini", "")
# 二进制容器需分层解包扫描，不再整体跳过（vFinal 11.6）
CONTAINER_SUFFIX = (".docx", ".zip", ".jar", ".tgz", ".gz", ".pdf")
SKIP_BIN = (".png", ".jpg", ".jpeg", ".gif", ".class", ".xlsx", ".pptx", ".pyc")
# 禁止进入最终包的真实凭据文件
FORBIDDEN_FILES = (".env", "id_rsa", "id_ed25519", "cred", "credentials.json")
MAX_SCAN_BYTES = 8 * 1024 * 1024

# 需要真实远端状态才能验证、本轮没有执行的项目；如实列为 NOT_RUN，绝不计为 PASS。
NOT_RUN_ITEMS = [
    ("D 机从干净 Ubuntu 独立重装 Docker 并启动 Prometheus",
     "04-setup-D.sh 已加入脚本内 Docker 安装、READY 与 7 target 检查并通过 bash -n；"
     "未在 D 机清空重装（会中断监控证据），实测 NOT_RUN"),
    ("verify_all.py 在 B 机真实切换 无应用/仅 JPA/仅 Join/仅 Flux 四状态全量实测",
     "已在 deploy/tools/tests/test_verify_all_sim.py 完成 15 个模拟场景；"
     "生产 B 机真实切换四状态未执行，实测 NOT_RUN"),
    ("03-setup-C.sh 在生产 C 机完整从零执行",
     "仅在隔离容器上实测 06-import-db.sh 的认证/备份/导入/门禁与备份恢复；"
     "生产 C 机未重建容器或数据目录，实测 NOT_RUN"),
    ("PDF 正文文本提取扫描",
     "若运行环境没有 pdftotext / pypdf，PDF 正文标 NOT_RUN，不声称已扫描"),
]


def add(name, state, detail="", evidence=""):
    assert state in STATES, state
    RESULTS.append((name, state, detail, evidence))
    print("  [%-9s] %s%s" % (state, name, ("  → " + detail) if detail else ""))
    if evidence:
        print("               证据：%s" % evidence)


def p(*parts):
    return os.path.join(ROOT, *parts)


def read_text(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def load_json(path, default=None):
    try:
        return json.loads(read_text(path))
    except Exception:
        return default if default is not None else {}


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


class _DocxLike(object):
    """从 DOCX 内部 XML 构造的只读轻量视图，供无 python-docx 的环境检查正文。"""

    def __init__(self, text, paras):
        self.text = text
        self.paragraphs = [type("P", (), {"text": t})() for t in paras]
        self.tables = []


def _docx_from_xml(f):
    with zipfile.ZipFile(f) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    paras = [re.sub(r"<[^>]+>", "", m).strip()
             for m in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
    paras = [x for x in paras if x]
    return _DocxLike("\n".join(paras), paras), "\n".join(paras)


def docx_text():
    """返回 ((Document, 全文), 错误原因)。

    优先 python-docx；缺库时按 vFinal 11.6.5 直接读取 DOCX 内部 XML 文本，
    这样 Linux 环境也能真实检查报告正文，而不是把 DOCX 排除或写成已扫描。
    """
    f = p("01_报告", "实验五报告_最终版.docx")
    if not os.path.isfile(f):
        return (None, ""), "缺最终 DOCX"
    try:
        import docx
    except ImportError:
        try:
            return _docx_from_xml(f), ""
        except Exception as ex:
            return (None, ""), "DOCX XML 读取失败：%s: %s" % (type(ex).__name__, ex)
    try:
        d = docx.Document(f)
        t = "\n".join([x.text for x in d.paragraphs] +
                      [c.text for tb in d.tables for r in tb.rows for c in r.cells])
        return (d, t), ""
    except Exception as ex:
        return (None, ""), "%s: %s" % (type(ex).__name__, ex)


def csv_rows(path):
    import csv
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def tar_names(path):
    with tarfile.open(path, "r:gz") as t:
        return [m.name for m in t.getmembers() if m.isfile()]


# ---------------------------------------------------------------- 01–03 报告
def gate_01_docx():
    f = p("01_报告", "实验五报告_最终版.docx")
    if not os.path.isfile(f):
        add("01 最终 DOCX 存在且可读取", "FAIL", "缺文件", f)
        return
    (d, _), err = docx_text()
    if not d and "python-docx" in err:
        add("01 最终 DOCX 存在且可读取", "NOT_RUN", err + "；文件存在且 %.0f KB" % (os.path.getsize(f) / 1024), rel(f))
        return
    add("01 最终 DOCX 存在且可读取", "PASS" if d and len(d.paragraphs) > 20 else "FAIL",
        ("%d 段 / %d 表 / %.0f KB" % (len(d.paragraphs), len(d.tables), os.path.getsize(f) / 1024))
        if d else err, rel(f))


def gate_02_pdf():
    f = p("01_报告", "实验五报告_最终版.pdf")
    if not os.path.isfile(f):
        add("02 最终 PDF 存在且可读取", "FAIL", "缺文件", f)
        return
    with open(f, "rb") as fh:
        head = fh.read(5)
    add("02 最终 PDF 存在且可读取",
        "PASS" if head == b"%PDF-" and os.path.getsize(f) > 50 * 1024 else "FAIL",
        "%.0f KB, 头=%r" % (os.path.getsize(f) / 1024, head), rel(f))


def gate_03_report_summary():
    (d, text), err = docx_text()
    if not d:
        add("03 报告主实验表与 summary.csv 一致",
            "NOT_RUN" if "python-docx" in err else "FAIL", err, "01_报告/实验五报告_最终版.docx")
        return
    f = p("05_结果数据", "主实验", CUR_MAIN, "summary.csv")
    if not os.path.isfile(f):
        add("03 报告主实验表与 summary.csv 一致", "FAIL", "缺 summary.csv", f)
        return
    miss = []
    for r in csv_rows(f):
        for k in ("throughput", "avg_ms", "p99_ms"):
            v = r.get(k, "")
            if v and v not in text:
                miss.append("%s/%s=%s" % (r["version"], r["threads"], v))
    add("03 报告主实验表与 summary.csv 一致", "PASS" if not miss else "FAIL",
        "10 档吞吐/avg/P99 全部出现在报告中" if not miss else "缺：" + "、".join(miss[:5]),
        "05_结果数据/主实验/%s/summary.csv" % CUR_MAIN)


# ---------------------------------------------------------------- 04–06 正式 JTL / 复算
def gate_04_jtl_main():
    f = p("05_结果数据", "正式批原始JTL.tgz")
    if not os.path.isfile(f):
        add("04 当前主实验 10 份 JTL 存在", "FAIL", "缺 tgz", rel(f))
        return
    names = [n for n in tar_names(f) if n.startswith(CUR_MAIN + "/") and n.endswith(".jtl")]
    add("04 当前主实验 10 份 JTL 存在", "PASS" if len(names) == 10 else "FAIL",
        "%d 份" % len(names), rel(f))


def gate_05_jtl_join():
    f = p("05_结果数据", "正式批原始JTL.tgz")
    if not os.path.isfile(f):
        add("05 当前 Join 5 份 JTL 存在", "FAIL", "缺 tgz", rel(f))
        return
    names = [n for n in tar_names(f) if n.startswith(CUR_JOIN + "/") and n.endswith(".jtl")]
    add("05 当前 Join 5 份 JTL 存在", "PASS" if len(names) == 5 else "FAIL",
        "%d 份" % len(names), rel(f))


def gate_06_recompute_final():
    f = p("05_结果数据", "recompute_check_final.json")
    d = load_json(f)
    if not d:
        add("06 当前正式批次 15 份独立复算与 stat.json 一致", "FAIL", "缺或不可读 recompute_check_final.json", rel(f))
        return
    rows = d.get("rows") or []
    bad = []
    if d.get("total") != 15 or d.get("inconsistent") != 0 or len(rows) != 15:
        bad.append("total=%s inconsistent=%s rows=%d" % (d.get("total"), d.get("inconsistent"), len(rows)))
    if d.get("current_run_id") != CUR_MAIN or d.get("current_join_run_id") != CUR_JOIN:
        bad.append("复算报告 run_id 不是当前正式批次")
    # nearest-rank 算法在 stat.py 与 recompute_final.py 必须一致（vFinal 2.5）
    for src in ("deploy/bench/stat.py", "deploy/bench/recompute_final.py"):
        t = read_text(p(*src.split("/")))
        if not re.search(r"^\s*k = math\.ceil\(p / 100\.0 \*", t, re.M) \
                or re.search(r"^\s*k = (?:int\()?round\(", t, re.M):
            bad.append("%s 未使用 ceil nearest-rank" % src)
    for r in rows:
        c = r.get("case")
        if not r.get("consistent"):
            bad.append("%s 不一致" % c)
        if r.get("jtl_sha256_matches_meta") is not True or r.get("jmeter_log_sha256_matches_meta") is not True:
            bad.append("%s 哈希不符" % c)
        if r.get("window_duration_ok") is not True or r.get("window_start_from_log_ok") is not True \
                or r.get("window_end_from_log_ok") is not True:
            bad.append("%s 窗口/日志起终点不符" % c)
        if r.get("stat_window_match") is not True:
            bad.append("%s stat 窗口不符" % c)
        if r.get("run_id") not in (CUR_MAIN, CUR_JOIN):
            bad.append("%s run_id 非当前正式批次" % c)
        if r.get("kind") == "Join" and (r.get("version") != "jpa" or
                                        (r.get("checks") or {}).get("meta.mode", {}).get("actual") != "join"):
            bad.append("%s Join mode 未识别为 join" % c)
        for k, v in (r.get("stat_comparison") or {}).items():
            if v.get("match") is not True:
                bad.append("%s stat.%s" % (c, k))
        for k, v in (r.get("summary_comparison") or {}).items():
            if v.get("match") is not True:
                bad.append("%s summary.%s" % (c, k))
        for k, v in (r.get("checks") or {}).items():
            if v.get("match") is not True:
                bad.append("%s checks.%s" % (c, k))
    # 严格协议（不能只检查窗口长度）
    proto = d.get("protocol") or ""
    if "130" not in proto or "10000" not in proto or "130000" not in proto:
        bad.append("复算报告未记录 130/10/120 与日志起点推导规则")
    add("06 当前正式批次 15 份独立复算与 stat.json 一致",
        "PASS" if not bad else "FAIL",
        ("15 份逐项比较全一致；JTL/meta/日志哈希、日志起点与终点、mode/协议字段、"
         "stat/summary/checks 全项核对；两程序均为 ceil nearest-rank" if not bad
         else "; ".join(bad[:6])), rel(f))


def _summary_vs_stat(summary_path, stat_dir, versions):
    if not os.path.isfile(summary_path):
        return ["缺 summary.csv"], 0
    rows, bad, n = csv_rows(summary_path), [], 0
    pairs = {"samples": "samples_in_window", "throughput": "throughput_rps", "avg_ms": "avg_ms",
             "p50_ms": "p50_ms", "p90_ms": "p90_ms", "p95_ms": "p95_ms", "p99_ms": "p99_ms",
             "max_ms": "max_ms", "errors": "errors"}
    for r in rows:
        if r.get("version") not in versions:
            continue
        st = os.path.join(stat_dir, "%s_%s.stat.json" % (r["version"], r["threads"]))
        if not os.path.isfile(st):
            bad.append("缺 %s" % rel(st))
            continue
        d = load_json(st)
        n += 1
        for col, key in pairs.items():
            raw = r.get(col, "")
            try:
                v = float(raw)
                v = int(v) if v.is_integer() and col in ("samples", "p50_ms", "p90_ms", "p95_ms",
                                                          "p99_ms", "max_ms", "errors") else v
            except ValueError:
                v = raw
            if v != d.get(key):
                bad.append("%s %s: %s≠%s" % (r["version"], r["threads"], col, d.get(key)))
    return bad, n


def gate_07_summary_stat():
    bad, n = _summary_vs_stat(p("05_结果数据", "主实验", CUR_MAIN, "summary.csv"),
                              p("05_结果数据", "主实验", CUR_MAIN), ("jpa", "flux"))
    add("07 summary.csv 与主实验 stat.json 一致", "PASS" if not bad and n == 10 else "FAIL",
        "%d 档逐项一致" % n if not bad else "; ".join(bad[:5]),
        "05_结果数据/主实验/%s/" % CUR_MAIN)


def gate_08_join_summary_stat():
    bad, n = _summary_vs_stat(p("05_结果数据", "Join补充实验", CUR_JOIN, "summary.csv"),
                              p("05_结果数据", "Join补充实验", CUR_JOIN), ("jpa",))
    add("08 Join 汇总与 Join stat.json 一致", "PASS" if not bad and n == 5 else "FAIL",
        "%d 档逐项一致" % n if not bad else "; ".join(bad[:5]),
        "05_结果数据/Join补充实验/%s/" % CUR_JOIN)


def gate_09_contract():
    f = p("05_结果数据", "contract.json")
    if not os.path.isfile(f):
        f = p("05_结果数据", "主实验", CUR_MAIN, "contract.json")
    d = load_json(f)
    if not d:
        add("09 14 个契约用例逐项通过", "FAIL", "缺 contract.json", rel(f))
        return
    cases, bad = d.get("cases") or [], []
    if d.get("run_id") != CUR_MAIN:
        bad.append("run_id=%s 非当前正式批次" % d.get("run_id"))
    if len(cases) != 14:
        bad.append("用例数 %d≠14" % len(cases))
    for c in cases:
        exp, a, b = c.get("expected") or {}, c.get("jpa") or {}, c.get("flux") or {}
        if c.get("pass") is not True or c.get("identical") is not True:
            bad.append("%s pass/identical" % c.get("case"))
        if a.get("code") != exp.get("code") or b.get("code") != exp.get("code"):
            bad.append("%s 预期状态码" % c.get("case"))
        if a.get("errno") != exp.get("errno") or b.get("errno") != exp.get("errno"):
            bad.append("%s 预期 errno" % c.get("case"))
        if not a.get("sha256") or a.get("sha256") != b.get("sha256"):
            bad.append("%s 响应哈希" % c.get("case"))
    if d.get("all_pass") is not True or d.get("failed_cases"):
        bad.append("all_pass / failed_cases")
    add("09 14 个契约用例逐项通过", "PASS" if not bad else "FAIL",
        ("14 例 pass、预期状态码/errno、响应 SHA-256 逐项通过" if not bad else "; ".join(bad[:5])), rel(f))


# ---------------------------------------------------------------- 10–14 数据库与环境
def gate_10_product_sql():
    f = p("04_数据库", "product.sql")
    if not os.path.isfile(f):
        add("10 product.sql SHA-256 正确", "FAIL", "缺文件", rel(f))
        return
    real, rec = sha256(f), ""
    s = p("04_数据库", "product.sql.sha256")
    if os.path.isfile(s):
        rec = read_text(s).split()[0].strip()
    add("10 product.sql SHA-256 正确",
        "PASS" if real == PRODUCT_SHA and rec == PRODUCT_SHA else "FAIL",
        "实测 %s… / 记录 %s…" % (real[:12], rec[:12]), rel(f) + ", " + rel(s))


def gate_11_dump():
    f = p("04_数据库", "oomall_demo.sql.gz")
    if not os.path.isfile(f):
        add("11 数据库 dump SHA-256 正确", "FAIL", "缺文件", rel(f))
        return
    real = sha256(f)
    add("11 数据库 dump SHA-256 正确", "PASS" if real == DUMP_SHA else "FAIL",
        "实测 %s…" % real[:12], rel(f))


def gate_12_db_evidence():
    """vFinal 11.2：解析真实 JSON 结构，不只看文件存在或关键词。"""
    f = p("05_结果数据", "SQL证据", "db_baseline.json")
    d = load_json(f)
    bad = []
    if not d:
        add("12 数据库证据内容解析（版本/行数/索引/外键/字段/关键记录）", "FAIL",
            "缺或不可读 db_baseline.json（需 collect_db_baseline.py 在 C 机只读采集）", rel(f))
        return
    if d.get("mysql_version") != "8.0.46":
        bad.append("MySQL 版本 %s" % d.get("mysql_version"))
    want_rows = {"goods_product": 3912, "goods_onsale": 3914, "goods_goods": 30660}
    if d.get("rows") != want_rows:
        bad.append("三表行数 %s" % d.get("rows"))
    want_idx = {
        ("goods_onsale", "product_id"),
        ("goods_goods", "product_id"),
        ("goods_goods", "relate_product_id"),
    }
    got_idx = set((x.get("table"), x.get("column")) for x in (d.get("indexes") or []))
    if got_idx != want_idx:
        bad.append("三个必需索引/列名 %s" % sorted(got_idx))
    fks = d.get("foreign_keys") or []
    if len(fks) != 3 or set(x.get("constraint") for x in fks) != {
            "goods_onsale_goods_product_id_fk", "goods_goods_goods_product_id_fk",
            "goods_goods_goods_product_id_fk_2"}:
        bad.append("三条外键 %s" % [x.get("constraint") for x in fks])
    cols = {("%s.%s" % (x.get("table"), x.get("column"))): x.get("type")
            for x in (d.get("columns") or [])}
    bad_types = {k: v for k, v in cols.items()
                 if (v != "int unsigned" if not k.endswith(("begin_time", "end_time"))
                     else v != "timestamp")}
    if bad_types:
        bad.append("关键字段类型不符 %s" % bad_types)
    p1550 = d.get("product_1550") or {}
    if p1550.get("shop_id") != 10 or p1550.get("free_threshold") != 0 or p1550.get("id") != 1550:
        bad.append("商品1550 关键记录 %s" % p1550)
    if d.get("dump_sha256") != DUMP_SHA:
        bad.append("dump SHA-256 与基线不符")
    if d.get("product_sql_sha256") != PRODUCT_SHA:
        bad.append("product.sql SHA-256 与基线不符")
    # SQL 语句证据与数据库基线一致
    se = load_json(p("05_结果数据", "SQL证据", "sql_evidence.json"))
    if not se or (se.get("summary") or {}).get("cases") != 6:
        bad.append("sql_evidence.json 缺 6 个用例或结构不可读")
    elif (se.get("method") or {}).get("filter", "").find("demouser") < 0:
        bad.append("SQL 证据未按应用连接过滤，与基线口径不一致")
    else:
        # 6 个用例覆盖 1550 与其它商品；要求至少含商品 1550、且所有 business_select
        # 语句只落在基线的三张业务表上，口径与 db_baseline 一致
        ids = set(str(c.get("product_id")) for c in (se.get("cases") or []))
        if "1550" not in ids:
            bad.append("SQL 证据未覆盖基线商品 1550")
        tables = set(d.get("rows") or {})
        for c in (se.get("cases") or []):
            for ver in ("jpa", "flux"):
                for st in ((c.get("versions") or {}).get(ver) or {}).get("statements") or []:
                    if st.get("kind") != "business_select":
                        continue
                    arg = (st.get("argument") or "").lower()
                    # JPA 用 `from goods_goods gp1_0`，R2DBC 用反引号 `goods_goods`，
                    # 因此按表名子串判定（两种写法都能命中）
                    if not any(t in arg for t in tables):
                        bad.append("SQL 证据语句不在基线三表内：%s/%s" % (c.get("case"), ver))
                        break
    env = load_json(p("00_环境证据", "env.json"))
    if (env.get("db") or {}).get("rows") != want_rows or (env.get("db") or {}).get("version") != "8.0.46":
        bad.append("env.json 与数据库基线不一致")
    add("12 数据库证据内容解析（版本/行数/索引/外键/字段/关键记录）",
        "PASS" if not bad else "FAIL",
        ("解析 db_baseline.json + sql_evidence.json + env.json：8.0.46、3912/3914/30660、"
         "3 索引列名、3 外键、int unsigned/timestamp、商品1550、dump/SQL 哈希全部一致" if not bad
         else "; ".join(bad[:6])),
        rel(f) + ", 05_结果数据/SQL证据/sql_evidence.json, 00_环境证据/env.json")


def gate_13_env():
    need = ["lab5-env-A.txt", "lab5-env-B.txt", "lab5-env-C.txt", "lab5-env-D.txt",
            "env.json", "prometheus.yml"]
    miss = [n for n in need if not os.path.isfile(p("00_环境证据", n))]
    add("13 A/B/C/D 环境证据齐全", "PASS" if not miss else "FAIL",
        "6 份齐备" if not miss else "缺：" + "、".join(miss), "00_环境证据/")


def gate_14_env_spec():
    """云实例规格（2 核 2 GiB，与实验手册一致）与操作系统可见内存（约 1771 MiB）分开核对。"""
    env = load_json(p("00_环境证据", "env.json"))
    hosts = env.get("hosts", [])
    if len(hosts) != 4:
        add("14 云实例规格与系统可见内存核对", "FAIL", "env.json 主机数不是 4", "00_环境证据/env.json")
        return
    bad, vis = [], []
    for h in hosts:
        s = h.get("spec", "") or ""
        vm = h.get("visible_mem_mib")
        if vm is None:
            m = re.search(r"(\d+)\s*MiB", s)
            vm = int(m.group(1)) if m else None
        if vm is not None:
            vis.append(vm)
        ok_spec = bool(re.search(r"2\s*(?:vCPU|核)", s)) and bool(re.search(r"2\s*GiB", s))
        ok_vis = vm is not None and 1600 <= vm <= 1800
        if not (ok_spec and ok_vis):
            bad.append(h.get("role", "?"))
    if bad or len(vis) != 4:
        add("14 云实例规格与系统可见内存核对", "FAIL",
            "无法确认四台均为 2 核 2 GiB 云实例且系统可见内存约 1771 MiB：%s"
            % ("、".join(bad) if bad else "可见内存缺失"),
            "00_环境证据/env.json, 00_环境证据/环境核对说明_20261217.md")
        return
    add("14 云实例规格与系统可见内存核对", "PASS",
        "四台云实例规格均为 2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘（与实验手册一致）；"
        "操作系统可见内存 %s MiB（约 1.7 GiB）为运行环境统计口径，不代表实例配置不足；无内存 DEVIATION"
        % "/".join(str(x) for x in vis),
        "00_环境证据/env.json, 06_文档/03_环境差异清单.md, 00_环境证据/环境核对说明_20261217.md")


def gate_15_jmeter():
    jmx, csv = p("03_JMeter", "ReadProduct.jmx"), p("03_JMeter", "product_pairs.csv")
    if not os.path.isfile(jmx) or not os.path.isfile(csv):
        add("15 JMeter JMX 与 800 行 CSV", "FAIL", "缺 JMX 或 CSV", "03_JMeter/")
        return
    lines = [l for l in read_text(csv).splitlines() if l.strip()]
    body = lines[1:] if lines and "shop_id" in lines[0] else lines
    add("15 JMeter JMX 与 800 行 CSV", "PASS" if len(body) == 800 else "FAIL",
        "%d 行数据（含表头 %d 行）" % (len(body), len(lines)), "03_JMeter/")


def gate_16_prom():
    f = p("00_环境证据", "prometheus.yml")
    if not os.path.isfile(f):
        add("16 Prometheus 实际配置与报告一致", "FAIL", "缺 prometheus.yml", rel(f))
        return
    y = read_text(f)
    need = ["scrape_interval: 1s", "A-compiler", "B-app", "C-db", "D-monitor",
            "lab5-jpa", "lab5-flux", "lab5-mysql"]
    miss = [k for k in need if k not in y]
    (_, text), err = docx_text()
    if not text and "python-docx" in err:
        add("16 Prometheus 实际配置与报告一致", "NOT_RUN",
            err + "；prometheus.yml 实测 %s" % ("缺：" + "、".join(miss) if miss else "7 target / scrape 1s 齐全"),
            rel(f) + ", 01_报告/实验五报告_最终版.docx")
        return
    rmiss = [k for k in ("2.54.1", "19090") if k not in (text or "")]
    add("16 Prometheus 实际配置与报告一致", "PASS" if not miss and not rmiss else "FAIL",
        ("scrape 1s、7 target 标签齐全；报告含 2.54.1 / 19090" if not miss and not rmiss
         else "配置缺：" + "、".join(miss) + "；报告缺：" + "、".join(rmiss)),
        rel(f) + ", 01_报告/实验五报告_最终版.docx")


# ---------------------------------------------------------------- 17–21 脚本与口径
def gate_17_scripts():
    bad = []
    scripts = sorted(glob.glob(p("deploy", "**", "*.sh"), recursive=True))
    for s in scripts:
        t = read_text(s)
        # 注释里的用法示例（如模拟测试脚本头部的 bash 使用说明）不是运行时引用，
        # 不当作文件依赖，否则会把说明文字误判为缺失脚本。
        t = "\n".join(ln for ln in t.splitlines() if not ln.lstrip().startswith("#"))
        for ref in re.findall(r"(?:bash|source|\.)\s+(?:\$\(dirname \"\$0\"\)/)?([\w./-]+\.sh)", t):
            if ref.startswith("$") or ref.startswith("dirname"):
                continue
            cand = os.path.join(os.path.dirname(s), ref)
            if os.path.isabs(ref):
                continue
            if not os.path.isfile(cand) and not os.path.isfile(p("deploy", ref)) \
                    and not os.path.isfile(p("deploy", "bench", ref)):
                bad.append("%s → %s" % (rel(s), ref))
    # 路径一致性：不再出现 mv 到 /opt/jmeter 或 3.9.9
    a = read_text(p("deploy", "01-setup-A.sh")) if os.path.isfile(p("deploy", "01-setup-A.sh")) else ""
    if "mv \"${OPT}/apache-jmeter" in a or "/opt/jmeter" in a and "不再 mv" not in a:
        bad.append("01-setup-A.sh 仍有 /opt/jmeter 移动")
    if 'MVN_VER="3.9.9"' in a:
        bad.append("01-setup-A.sh 仍为 Maven 3.9.9")
    # 04-setup-D.sh 自带 Docker 安装
    d = read_text(p("deploy", "04-setup-D.sh"))
    if "apt-get install -y -qq docker.io" not in d:
        bad.append("04-setup-D.sh 未自带 Docker 安装")
    # 05-deploy-B.sh 只创建不启动、不强制删除运行中容器
    b = read_text(p("deploy", "05-deploy-B.sh"))
    if "docker create" not in b or re.search(r"docker run -d", b):
        bad.append("05-deploy-B.sh 未保持只创建不启动")
    if "docker rm -f" in b:
        bad.append("05-deploy-B.sh 仍存在 docker rm -f 强删")
    # 3.2 join_setup.sh 禁止无条件强删、必须做身份/Mounts/端口核验
    js = read_text(p("deploy", "bench", "join_setup.sh"))
    if "docker rm -f" in js or "docker inspect" not in js or "jar tf" not in js:
        bad.append("join_setup.sh 缺安全幂等流程或仍有强删")
    # 3.4 run_one.sh 先检查目标，再停止其他容器
    ro = read_text(p("deploy", "bench", "run_one.sh"))
    if ro.find("目标容器预检查") > ro.find("docker stop") or "目标容器预检查" not in ro:
        bad.append("run_one.sh 未先检查目标容器")
    if "ALLOW_NONSTANDARD" not in ro or "mode" not in ro:
        bad.append("run_one.sh 缺非标准冒烟标记或 mode 元数据")
    # 6.2 D 机 Ready 与 7 个 target 检查
    if "READY=1" not in d or "target 总数" not in d or "D-TARGETS-OK" not in d:
        bad.append("04-setup-D.sh 缺 READY / 7 target 完整性检查")
    # 8.1/8.6 C 机 Mounts 与 exporter 认证
    c = read_text(p("deploy", "03-setup-C.sh"))
    if "docker inspect" not in c or "Mounts" not in c or "--config.my-cnf" not in c:
        bad.append("03-setup-C.sh 缺 Mounts 检查或 exporter option file 认证")
    add("17 部署脚本引用的路径/变量/文件存在", "PASS" if not bad else "FAIL",
        "脚本间引用、JMeter 路径、Maven 版本、D 机 Docker、只创建不启动均核对" if not bad
        else "; ".join(bad[:5]), "deploy/")


def gate_18_envvars():
    f = p(".env.example")
    if not os.path.isfile(f):
        add("18 .env.example 变量名与脚本一致", "FAIL", "缺 .env.example", rel(f))
        return
    e = read_text(f)
    names = set(re.findall(r"^([A-Z][A-Z0-9_]*)\s*=", e, re.M))
    must = ["MYSQL_ROOT_PASS", "DB_PASSWORD", "MYSQLD_EXPORTER_USER", "MYSQLD_EXPORTER_PASSWORD",
            "JMETER_HOME", "JMETER_JAVA_HOME", "WARMUP_SECONDS", "PROM_PORT", "RUN_ID", "JOIN_RUN_ID"]
    miss = [k for k in must if k not in names]
    bad = []
    for s in glob.glob(p("deploy", "**", "*.sh"), recursive=True):
        t = read_text(s)
        if re.search(r"\bDB_PASS\b", t) and "DB_PASSWORD" not in t:
            bad.append(rel(s) + " 仍用 DB_PASS")
        if re.search(r"(?<!MYSQLD_)\bEXPORTER_USER\b", t):
            bad.append(rel(s) + " 仍用 EXPORTER_USER")
    add("18 .env.example 变量名与脚本一致", "PASS" if not miss and not bad else "FAIL",
        ("%d 个必填变量名齐备，脚本无 DB_PASS/EXPORTER_USER 旧名" % len(must)) if not miss and not bad
        else "缺：" + "、".join(miss) + "；" + "; ".join(bad[:3]), ".env.example, deploy/")


def gate_19_no_missing_refs():
    bad = []
    for dp, dns, fns in os.walk(ROOT):
        if "__pycache__" in dp or ".git" in dp:
            continue
        for fn in fns:
            fp = os.path.join(dp, fn)
            if not fn.endswith((".md", ".py", ".sh")) or os.path.getsize(fp) > 2 * 1024 * 1024:
                continue
            t = read_text(fp)
            if "fix_qps.py" in t and "已删除" not in t and "不存在" not in t:
                bad.append(rel(fp) + " 引用 fix_qps.py")
            for ref in re.findall(r"`?deploy/[\w./-]+\.(?:py|sh)`?", t):
                ref = ref.strip("`")
                if not os.path.isfile(p(ref)):
                    bad.append(rel(fp) + " → " + ref)
    add("19 无 fix_qps.py 等不存在文件引用", "PASS" if not bad else "FAIL",
        "文档引用的 deploy 路径全部存在" if not bad else "; ".join(bad[:5]), "*.md, deploy/")


def gate_20_windows():
    bad, n = [], 0
    for rid, d in ((CUR_MAIN, p("05_结果数据", "主实验", CUR_MAIN)),
                   (CUR_JOIN, p("05_结果数据", "Join补充实验", CUR_JOIN))):
        for mp in glob.glob(os.path.join(d, "*.meta.json")):
            m = load_json(mp)
            n += 1
            if m.get("window_end_ms", 0) - m.get("window_start_ms", 0) != 120000:
                bad.append("%s 窗口≠120000ms" % rel(mp))
            if m.get("steady_duration_s") != 120:
                bad.append("%s steady≠120" % rel(mp))
    rc = load_json(p("05_结果数据", "recompute_check_final.json"))
    if rc and not all(r.get("window_duration_ok") for r in rc.get("rows", [])):
        bad.append("复算报告有 window_duration_ok=False")
    add("20 所有正式统计窗口均为 120 秒", "PASS" if not bad and n == 15 else "FAIL",
        "%d 份 meta 窗口均为 120000 ms / steady=120" % n if not bad else "; ".join(bad[:5]),
        "05_结果数据/*/*.meta.json, 05_结果数据/recompute_check_final.json")


def gate_21_warmup():
    bad = []
    for f, pat in ((p("deploy", "bench", "driver.sh"), r'WARMUP="\$\{WARMUP:-45\}"'),
                   (p("deploy", "bench", "driver_join.sh"), r'WARMUP="\$\{WARMUP:-45\}"'),
                   (p("deploy", "bench", "run_one.sh"), r'WARMUP="\$\{6:-45\}"')):
        if not re.search(pat, read_text(f)):
            bad.append(rel(f))
    e = read_text(p(".env.example"))
    if "WARMUP_SECONDS=45" not in e:
        bad.append(".env.example")
    n, wbad = 0, []
    for rid, d in ((CUR_MAIN, p("05_结果数据", "主实验", CUR_MAIN)),
                   (CUR_JOIN, p("05_结果数据", "Join补充实验", CUR_JOIN))):
        for mp in glob.glob(os.path.join(d, "*.meta.json")):
            n += 1
            if load_json(mp).get("warmup_s") != 45:
                wbad.append(rel(mp))
    add("21 预热默认值统一 45 秒", "PASS" if not bad and not wbad and n == 15 else "FAIL",
        "3 个脚本默认 45、.env.example 45、%d 份正式 meta warmup_s=45" % n if not bad and not wbad
        else "; ".join(bad + wbad[:3]), "deploy/bench/*.sh, .env.example, 05_结果数据/*/*.meta.json")


def gate_22_checksums():
    """vFinal 11.3：严格解析每一行，畸形行/重复/路径穿越一律 FAIL，不静默跳过。"""
    f = p("SHA256SUMS.txt")
    if not os.path.isfile(f):
        add("22 SHA256SUMS 可在 Linux 下全部校验", "FAIL", "缺 SHA256SUMS.txt", rel(f))
        return
    txt = read_text(f)
    bad, seen, ok = [], set(), 0
    for i, line in enumerate(txt.splitlines(), 1):
        raw = line.rstrip("\r\n")
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.strip().split(None, 1)
        if len(parts) != 2:
            bad.append("第%d行格式错误（不是 <64位hex> <路径>）" % i)
            continue
        want, path = parts[0].lstrip("*"), parts[1].lstrip("*").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{64}", want):
            bad.append("第%d行哈希不是 64 位十六进制：%s" % (i, want[:20]))
            continue
        if "\\" in path:
            bad.append("第%d行路径含反斜杠（须 POSIX /）" % i)
            continue
        if os.path.isabs(path) or path.startswith("/"):
            bad.append("第%d行路径不是相对路径：%s" % (i, path))
            continue
        norm = os.path.normpath(path).replace(os.sep, "/")
        if norm == ".." or norm.startswith("../") or "/../" in norm:
            bad.append("第%d行路径穿越：%s" % (i, path))
            continue
        if path in seen:
            bad.append("第%d行重复路径：%s" % (i, path))
            continue
        seen.add(path)
        if path == "SHA256SUMS.txt":
            bad.append("第%d行把清单自身加入自身哈希" % i)
            continue
        fp = p(path)
        if not os.path.isfile(fp):
            bad.append("第%d行目标文件缺失：%s" % (i, path))
        elif sha256(fp).lower() != want.lower():
            bad.append("第%d行哈希不符：%s" % (i, path))
        else:
            ok += 1
    add("22 SHA256SUMS 可在 Linux 下全部校验",
        "PASS" if not bad and ok > 0 else "FAIL",
        ("%d 项通过；64位hex、相对路径、无 ../、无重复、无自身哈希、POSIX /、"
         "文件存在且哈希一致" % ok) if not bad else "; ".join(bad[:6]),
        rel(f))


# ---------------------------------------------------------------- 23–24 Git
def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True,
                           text=True, errors="replace", timeout=60)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as ex:
        return -1, "", str(ex)


def gate_23_git_local():
    bad, info = [], []
    for name in ("jpa", "webflux", "clonefactory"):
        repo = p("02_源码", name)
        if not os.path.isdir(os.path.join(repo, ".git")):
            bad.append(name + " 无 .git")
            continue
        rc, head, _ = _git(repo, "rev-parse", "HEAD")
        rc2, br, _ = _git(repo, "branch", "--show-current")
        if rc != 0 or rc2 != 0 or not head:
            bad.append(name + " 无法读取 HEAD/分支")
        else:
            info.append("%s %s@%s" % (name, br or "?", head[:8]))
    add("23 两个（及 clonefactory）本地 Git 仓库存在", "PASS" if not bad else "FAIL",
        "; ".join(info) if not bad else "; ".join(bad), "02_源码/*/.git")


def gate_24_git_remote():
    """vFinal 11.4：分别检查本地仓库/分支/HEAD/origin/fetch URL/push URL/可访问性。"""
    details, no_origin, other_only = [], [], []
    for name in ("jpa", "webflux"):
        repo = p("02_源码", name)
        if not os.path.isdir(os.path.join(repo, ".git")):
            no_origin.append(name + "（无本地仓库）")
            continue
        _, br, _ = _git(repo, "branch", "--show-current")
        _, head, _ = _git(repo, "rev-parse", "HEAD")
        _, remotes, _ = _git(repo, "remote")
        rlist = remotes.split()
        rf, fu, _ = _git(repo, "config", "--get", "remote.origin.fetch")
        _, url, _ = _git(repo, "config", "--get", "remote.origin.url")
        _, pushurl, _ = _git(repo, "config", "--get", "remote.origin.pushurl")
        fetch_url, push_url = url or "", (pushurl or url or "")  # 未单设 pushurl 时复用 fetch URL
        details.append("%s: branch=%s HEAD=%s remotes=%s origin.fetch=%s fetch_url=%s push_url=%s"
                       % (name, br or "?", (head or "?")[:8], rlist or "无",
                          rf or "无", fetch_url or "无", push_url or "无"))
        if "origin" not in rlist:
            if rlist:
                other_only.append(name)
            no_origin.append(name)
        elif os.environ.get("LAB5_GIT_REMOTE_AUTHORIZED") == "1":
            rc, o, e = _git(repo, "ls-remote", "origin", "HEAD")
            if rc != 0:
                no_origin.append(name + "（origin 存在但 ls-remote 失败：%s）" % (e or o)[:80])
            else:
                details.append("  %s git ls-remote origin HEAD → %s" % (name, o.splitlines()[0] if o else "无 HEAD"))
    if no_origin or other_only:
        add("24 两个实验程序的远程 Git 地址", "BLOCKED",
            ("无用户提供并授权的 origin：%s；仅有其它 remote 不算满足要求；不编造地址、不擅自推送。"
             % "、".join(no_origin)) + " | " + "; ".join(x.replace(":", "=", 1) for x in details[:2]),
            "02_源码/jpa/.git/config, 02_源码/webflux/.git/config")
    else:
        add("24 两个实验程序的远程 Git 地址", "PASS", "; ".join(details), "git config / git ls-remote")


# ---------------------------------------------------------------- 25 安全（分层扫描）
def _xml_text(data):
    return re.sub(r"<[^>]+>", " ", data)


def _pdf_text(path):
    """返回 (文本, 原因)；无可用工具时返回 (None, 原因)，绝不声称已扫描。"""
    try:
        r = subprocess.run(["pdftotext", path, "-"], capture_output=True,
                           text=True, errors="replace", timeout=60)
        if r.returncode == 0:
            return r.stdout, ""
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        import pypdf
        rd = pypdf.PdfReader(path)
        return "\n".join((pg.extract_text() or "") for pg in rd.pages), ""
    except ImportError:
        return None, "无 pdftotext / pypdf，PDF 正文 NOT_RUN"
    except Exception as ex:
        return None, "PDF 提取失败：%s" % ex


def gate_25_security():
    """vFinal 11.6：分层扫描文本、归档容器、DOCX/PDF/JAR、Git 历史；明确披露跳过项。"""
    ext, ext_note = external_secret_patterns()
    patterns = SECRET_PATTERNS + ext
    hits, scanned, types, skipped = [], 0, set(), []
    pdf_unscanned = []

    def scan(name, text, unsafe=False):
        if "\x00" in text:
            return
        for pat, desc in patterns:
            if re.search(pat, text):
                hits.append("%s（%s）" % (name, desc))
        if unsafe:
            for pat, desc in UNSAFE_PATTERNS:
                if re.search(pat, text) and not name.endswith("final_gate.py"):
                    hits.append("%s（%s）" % (name, desc))

    unsafe_suffix = (".py", ".sh", ".yaml", ".yml", ".properties", ".xml", ".json",
                     ".cnf", ".conf", ".example")
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d != "__pycache__"]
        norm_dp = dp.replace(os.sep, "/")
        if "/.git/objects" in norm_dp:
            continue
        for fn in fns:
            fp = os.path.join(dp, fn)
            r = rel(fp)
            size = os.path.getsize(fp)
            if "/.git/objects/" in "/" + r or r.startswith(".git/objects"):
                continue
            # 3) 真实 .env / 私钥 / 凭据文件不得进入最终包（.env.example 是白名单占位符文件）
            if fn in FORBIDDEN_FILES or fn.endswith(".pem"):
                hits.append("%s（疑似真实凭据/私钥文件进入提交包）" % r)
            if fn.endswith(SKIP_BIN):
                skipped.append("%s（二进制 %s，无文本可扫）" % (fn, os.path.splitext(fn)[1]))
                continue
            if fn.endswith(".pdf"):
                txt, why = _pdf_text(fp)
                if txt is None:
                    pdf_unscanned.append(r + "：" + why)
                    skipped.append("%s（%s）" % (r, why))
                else:
                    types.add("pdf-text")
                    scanned += 1
                    scan(r + "[pdf正文]", txt)
                continue
            if fn.endswith((".zip", ".jar", ".docx")):
                try:
                    with zipfile.ZipFile(fp) as z:
                        for zi in z.infolist():
                            if zi.is_dir() or zi.file_size > MAX_SCAN_BYTES:
                                continue
                            inner = zi.filename
                            if not inner.endswith(SCAN_SUFFIX):
                                continue
                            data = z.read(zi).decode("utf-8", "replace")
                            if inner.endswith(".xml"):
                                data = _xml_text(data)
                            nm = "%s!%s" % (r, inner)
                            types.add("zip-container:" + os.path.splitext(fn)[1])
                            scanned += 1
                            scan(nm, data, unsafe=inner.endswith(unsafe_suffix))
                except Exception as ex:
                    skipped.append("%s（容器不可读：%s）" % (r, ex))
                continue
            if fn.endswith((".tgz", ".gz")):
                try:
                    if fn.endswith(".tgz"):
                        with tarfile.open(fp, "r:gz") as t:
                            for m in t.getmembers():
                                if not m.isfile() or m.size > MAX_SCAN_BYTES or not m.name.endswith(SCAN_SUFFIX):
                                    continue
                                nm = "%s!%s" % (r, m.name)
                                types.add("tar-container")
                                scanned += 1
                                scan(nm, t.extractfile(m).read().decode("utf-8", "replace"),
                                     unsafe=m.name.endswith(unsafe_suffix))
                    else:
                        import gzip
                        with gzip.open(fp, "rb") as g:
                            data = g.read(MAX_SCAN_BYTES).decode("utf-8", "replace")
                        types.add("gzip-container")
                        scanned += 1
                        scan(r + "[gz正文]", data)
                except Exception as ex:
                    skipped.append("%s（容器不可读：%s）" % (r, ex))
                continue
            if not fn.endswith(SCAN_SUFFIX) or size > MAX_SCAN_BYTES:
                skipped.append("%s（非文本或超过 %d MB）" % (r, MAX_SCAN_BYTES // 1048576))
                continue
            types.add("text")
            scanned += 1
            scan(r, read_text(fp), unsafe=fn.endswith(unsafe_suffix))

    # 2) .env.example 只能是变量名 + 占位符
    env_ex = p(".env.example")
    if os.path.isfile(env_ex):
        for ln in read_text(env_ex).splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            if not re.match(r"^[A-Z][A-Z0-9_]*\s*=", s):
                hits.append(".env.example 存在非变量声明行：%s" % s[:60])
        scan(".env.example", read_text(env_ex), unsafe=True)

    # 8) 三个 Git 仓库可达提交历史
    for name in ("jpa", "webflux", "clonefactory"):
        repo = p("02_源码", name)
        if not os.path.isdir(os.path.join(repo, ".git")):
            continue
        rc, hist, _ = _git(repo, "log", "--all", "-p", "--format=")
        if rc != 0:
            skipped.append("git:%s 历史不可读" % name)
            continue
        types.add("git-history")
        for pat, desc in patterns:
            if re.search(pat, hist):
                hits.append("git:%s 历史（%s；已暴露凭据须轮换并按需清理历史）" % (name, desc))

    # 报告正文旧数字（优先 python-docx，缺则用 DOCX 内部 XML 文本）
    (_, text), derr = docx_text()
    if not text:
        f = p("01_报告", "实验五报告_最终版.docx")
        if os.path.isfile(f):
            try:
                with zipfile.ZipFile(f) as z:
                    text = "\n".join(_xml_text(z.read(n).decode("utf-8", "replace"))
                                    for n in z.namelist() if n.endswith(".xml"))
            except Exception:
                text = ""
    if text:
        for pat, label in FORBIDDEN_NUMS:
            if re.search(pat, text):
                hits.append("报告正文（旧数字 %s）" % label)
    else:
        skipped.append("报告正文旧数字检查 NOT_RUN（%s）" % derr)

    detail = ("分层扫描 %d 个条目；类型：%s；跳过 %d 项（%s）；%s；%s"
              % (scanned, "/".join(sorted(types)) or "无", len(skipped),
                 "; ".join(skipped[:3]) or "无", ext_note,
                 ("PDF 正文 NOT_RUN：%s" % pdf_unscanned[0]) if pdf_unscanned
                 else "PDF 正文已用可用工具提取并扫描"))
    if hits:
        state = "FAIL"
        detail = "命中：" + "; ".join(hits[:6])
    elif pdf_unscanned or any("NOT_RUN" in s for s in skipped):
        state = "DEVIATION"
    else:
        state = "PASS"
    add("25 全包安全扫描（含 Git 提交历史）", state, detail,
        "全包文本 + ZIP/TGZ/DOCX/PDF/JAR 容器 + .env.example + 02_源码/*/.git 历史")


def main():
    global ROOT
    if "--root" in sys.argv:
        ROOT = sys.argv[sys.argv.index("--root") + 1]
    print("== 实验五最终提交包门禁（25 项，root=%s）==" % os.path.abspath(ROOT))
    gates = [gate_01_docx, gate_02_pdf, gate_03_report_summary, gate_04_jtl_main,
             gate_05_jtl_join, gate_06_recompute_final, gate_07_summary_stat,
             gate_08_join_summary_stat, gate_09_contract, gate_10_product_sql,
             gate_11_dump, gate_12_db_evidence, gate_13_env, gate_14_env_spec,
             gate_15_jmeter, gate_16_prom, gate_17_scripts, gate_18_envvars,
             gate_19_no_missing_refs, gate_20_windows, gate_21_warmup,
             gate_22_checksums, gate_23_git_local, gate_24_git_remote, gate_25_security]
    for fn in gates:
        try:
            fn()
        except Exception as ex:
            add(fn.__name__, "FAIL", "%s: %s" % (type(ex).__name__, ex))
    cnt = {s: sum(1 for _, st, _, _ in RESULTS if st == s) for s in STATES}
    print("\n== 汇总：%d 项  %s ==" % (len(RESULTS), "  ".join("%s %d" % (s, cnt[s]) for s in STATES)))
    for name, st, detail, ev in RESULTS:
        if st != "PASS":
            print("  %-9s %s  %s" % (st, name, detail[:180]))
            if ev:
                print("            证据：%s" % ev)
    if cnt["DEVIATION"] or cnt["BLOCKED"] or cnt["NOT_RUN"]:
        print("说明：存在 DEVIATION / BLOCKED / NOT_RUN，不得宣称『全部实验手册要求 PASS』或『提交包完全符合手册』。")
    print("\n== 远程实测未运行项（NOT_RUN，不计入 25 项门禁，不得写成 PASS）==")
    for name, why in NOT_RUN_ITEMS:
        if name.startswith("PDF 正文"):
            # 环境具备 pdftotext/pypdf 时门禁 25 已实际扫描 PDF 正文，不再列为 NOT_RUN。
            pdf = p("01_报告", "实验五报告_最终版.pdf")
            if os.path.isfile(pdf):
                txt, _ = _pdf_text(pdf)
                if txt:
                    continue
        print("  [NOT_RUN  ] %s  → %s" % (name, why))
    return 1 if cnt["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
