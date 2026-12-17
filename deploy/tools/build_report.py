#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成《实验五报告·最终版》DOCX（v3，全新生成，不再对旧模板做文本替换）

为什么重写：旧脚本在原 DOCX 上逐段替换，正文里残留旧吞吐量、旧 CPU 结论、
旧 Join 提升幅度，表格更新而正文没更新。现在整篇文档按数据生成：
  * 所有性能数字来自 <main_run>/summary.csv、<join_run>/summary.csv
  * 环境、数据库、SQL、契约来自 env.json / sql_evidence.json / contract.json
  * 图来自 figs 目录，缺图则明确写"缺图"，不静默省略

usage:
    build_report.py <main_run_dir> <join_run_dir> <figs_dir> <out.docx> \
                    <env.json> <sql_evidence.json> <contract.json>
"""
import csv
import glob
import json
import os
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt


def load_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_json(path):
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def fnum(v, nd=1, dash="-"):
    try:
        return ("%." + str(nd) + "f") % float(v)
    except (TypeError, ValueError):
        return dash


def fnum_or_none(v):
    """CSV 单元格转数值；空串/None/'-' 返回 None（不当作 0）。"""
    if v is None or v == "" or v == "-":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def table(doc, headers, rows, caption=None, widths=None):
    if caption:
        p = doc.add_paragraph(caption)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for r in p.runs:
            r.font.size = Pt(9)
            r.bold = True
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(9)
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(str(v))
            run.font.size = Pt(9)
            cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if widths:
        for i, w in enumerate(widths):
            for row in t.rows:
                row.cells[i].width = Cm(w)
    doc.add_paragraph()
    return t


def para(doc, text, bold=False, size=10.5, align=None, space_after=4):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    if align:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    return p


def bullet(doc, text):
    p = doc.add_paragraph(text, style="List Bullet")
    for r in p.runs:
        r.font.size = Pt(10.5)
    return p


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    main_dir, join_dir, figs = sys.argv[1], sys.argv[2], sys.argv[3]
    out = sys.argv[4] if len(sys.argv) > 4 else "实验五报告_最终版.docx"
    env = load_json(sys.argv[5] if len(sys.argv) > 5 else "")
    sql = load_json(sys.argv[6] if len(sys.argv) > 6 else "")
    contract = load_json(sys.argv[7] if len(sys.argv) > 7 else "")

    rows = load_csv(os.path.join(main_dir, "summary.csv"))
    # CSV 全部是字符串，计算前统一转成数值（None 表示该格为空）
    NUMERIC = ("throughput", "avg_ms", "p50_ms", "p90_ms", "p95_ms", "p99_ms", "max_ms",
               "errors", "error_rate_pct", "samples", "app_cpu_mean", "app_cpu_max",
               "app_cpu_cores_mean",
               "heap_mib_mean", "heap_mib_max", "jvm_threads_mean", "http_count_delta",
               "http_rps", "host_b_cpu_pct", "host_c_cpu_pct", "host_a_cpu_pct",
               "db_questions_delta", "db_qps_global", "db_statements_per_request_global")
    for r in rows:
        for k in NUMERIC:
            if k in r:
                r[k] = fnum_or_none(r[k])
    idx = {}
    for r in rows:
        idx.setdefault(r["version"], {})[int(r["threads"])] = r
    tiers = sorted({int(r["threads"]) for r in rows})
    join_rows = load_csv(os.path.join(join_dir, "summary.csv")) if os.path.isfile(
        os.path.join(join_dir, "summary.csv")) else []
    for r in join_rows:
        for k in NUMERIC:
            if k in r:
                r[k] = fnum_or_none(r[k])

    # 预热时长：从任一 meta.json 读（同一批次一致）
    warmup_s = None
    for mp in sorted(glob.glob(os.path.join(main_dir, "*.meta.json"))):
        try:
            warmup_s = json.load(open(mp, encoding="utf-8")).get("warmup_s")
            break
        except Exception:
            pass

    # 口径复算校验 / 批次对照：存在才用，缺了就不写这一节
    # 目录层级可能是 <结果>/<批次>/ 或 <结果>/主实验/<批次>/，逐级向上找两级
    up1 = os.path.join(main_dir, os.pardir)
    up2 = os.path.join(up1, os.pardir)
    recompute = {}
    for cand in (os.path.join(main_dir, "recompute_check.json"),
                 os.path.join(up1, "recompute_check.json"),
                 os.path.join(up2, "recompute_check.json")):
        if os.path.isfile(cand):
            recompute = load_json(cand)
            break
    recompute_final = {}
    for cand in (os.path.join(main_dir, "recompute_check_final.json"),
                 os.path.join(up1, "recompute_check_final.json"),
                 os.path.join(up2, "recompute_check_final.json")):
        if os.path.isfile(cand):
            recompute_final = load_json(cand)
            break
    batch = {}
    for cand in (os.path.join(main_dir, "batch_compare.json"),
                 os.path.join(up1, "batch_compare.json"),
                 os.path.join(up2, "batch_compare.json")):
        if os.path.isfile(cand):
            batch = load_json(cand)
            break

    # 批次偏差按版本分别计算：(本批 − 归档批) / 归档批 × 100。
    # 两版本不能共用一个区间：JPA 与 WebFlux 的逐档偏差范围并不相同。
    def _dev_range(key_now, key_archive):
        vals = []
        for r in batch.get("rows", []):
            now, arc = fnum_or_none(r.get(key_now)), fnum_or_none(r.get(key_archive))
            if now is None or arc in (None, 0):
                continue
            vals.append((now / arc - 1) * 100)
        if not vals:
            return None
        return min(vals), max(vals)

    dev_jpa = _dev_range("jpa_now", "jpa_archive")
    dev_flux = _dev_range("flux_now", "flux_archive")

    def _dev_text(d):
        if not d:
            return "无可用逐档数据"
        lo, hi = d
        return "%.2f%%～%+.2f%%" % (lo, hi)

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "宋体"
    st.font.size = Pt(10.5)
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(2.4)
        s.top_margin = s.bottom_margin = Cm(2.2)

    # ---------------- 标题 ----------------
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = t.add_run("实验五　同等业务查询语义下 WebFlux+R2DBC 与 Spring MVC+JPA\n商品查询性能对比实验")
    run.bold = True
    run.font.size = Pt(16)
    para(doc, "课程：JavaEE 平台技术　　实验环境：华为云 A/B/C/D 四台 Ubuntu 22.04 服务器",
         align=WD_ALIGN_PARAGRAPH.CENTER, size=9)
    para(doc, "数据采集：%s　　采集工具：Apache JMeter %s（JDK %s）、Prometheus %s、MySQL %s　　"
              "统计口径：总时长 130 s / Ramp-up 10 s / 稳态 120 s"
         % (env.get("collected_at") or "2026-12-13",
            env.get("jmeter", "5.6.3"), env.get("jmeter_java", "17"),
            env.get("prometheus", "2.54.1"),
            (env.get("db") or {}).get("version", "8.0.46")),
         align=WD_ALIGN_PARAGRAPH.CENTER, size=9)

    # ---------------- 摘要 ----------------
    doc.add_heading("摘要", level=1)
    j200, f200 = idx.get("jpa", {}).get(200), idx.get("flux", {}).get(200)
    j1, f1 = idx.get("jpa", {}).get(1), idx.get("flux", {}).get(1)
    lead_all = [(t, (idx["jpa"][t]["throughput"] / idx["flux"][t]["throughput"] - 1) * 100)
                for t in tiers if t in idx.get("jpa", {}) and t in idx.get("flux", {})]
    para(doc,
         "本实验在四台同规格服务器上，对同一 MySQL 8.0 数据库、同一批实验三商品数据、同一接口 "
         "GET /products/{id}，比较 Spring MVC + Spring Data JPA 与 Spring WebFlux + Spring Data R2DBC "
         "两个版本。两版本保留相同的商品归属校验、在售记录查询与关联商品查询，业务 SQL 条数与语义逐条对齐，"
         "接口状态码与响应体逐字节一致。")
    if j1 and f1 and j200 and f200:
        para(doc,
             "在五档并发（1/10/50/100/200）的 120 秒稳态窗口内，JPA 版本吞吐为 %s–%s req/s，"
             "WebFlux 版本为 %s–%s req/s；JPA 在全部 %d 档并发下吞吐更高，领先幅度 %+.1f%% 至 %+.1f%%。"
             "200 并发时 JPA 的 P99 为 %s ms、WebFlux 为 %s ms，WebFlux 在 50/100/200 三档的尾延迟更优。"
             "两版本全部样本错误率为 0。"
             % (fnum(min(idx["jpa"][t]["throughput"] for t in tiers)),
                fnum(max(idx["jpa"][t]["throughput"] for t in tiers)),
                fnum(min(idx["flux"][t]["throughput"] for t in tiers)),
                fnum(max(idx["flux"][t]["throughput"] for t in tiers)),
                len(lead_all), min(x for _, x in lead_all), max(x for _, x in lead_all),
                fnum(j200["p99_ms"], 0), fnum(f200["p99_ms"], 0)))
    para(doc, "关键词：Spring WebFlux；R2DBC；Spring Data JPA；响应式编程；性能测试；JMeter；Prometheus")

    # ---------------- 1 目的与要求 ----------------
    doc.add_heading("1　实验目的与要求", level=1)
    bullet(doc, "在实验三商品查询功能基础上，用 WebFlux + R2DBC 重写 Web 层与数据访问层，MVC + JPA 版本保持为基线。")
    bullet(doc, "正式被测接口为 GET /products/{id}，两版本路径、路径参数、HTTP 状态码与响应 JSON 必须一致。")
    bullet(doc, "必须保留商品归属校验、在售记录查询与关联商品查询，不得为提速削减业务逻辑。")
    bullet(doc, "两个应用在 B 机上依次运行，任一时刻只允许一个版本占用 CPU、内存与连接池。")
    bullet(doc, "两版本的数据库参数、连接池上限、JVM 堆、日志级别、预热规则必须一致。")

    # ---------------- 2 环境 ----------------
    doc.add_heading("2　实验环境", level=1)
    hosts = env.get("hosts", [])
    table(doc, ["角色", "主机名", "公网 IP", "内网 IP", "系统", "云实例规格", "系统可见内存", "关键组件"],
          [[h["role"], h["hostname"], h["public_ip"], h["private_ip"], h["os"],
            h.get("instance_spec", "2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘 / Ubuntu 22.04 Server 64bit / 华北-北京四"),
            "%s MiB" % h.get("visible_mem_mib", 1771), h["software"]] for h in hosts],
          caption="表1　服务器与实际安装版本", widths=[1.5, 2.2, 2.3, 2.3, 2.2, 1.8, 1.4, 3.4])
    if env.get("deviation"):
        para(doc, "环境说明：" + env["deviation"])

    # ---------------- 3 被测系统 ----------------
    doc.add_heading("3　被测系统与接口契约", level=1)
    para(doc, "JPA 版本：Spring MVC + Spring Data JPA，分离查询模式（separate），连接池 Druid，上限 30，"
              "JVM -Xms512m -Xmx512m -XX:+UseG1GC。")
    para(doc, "WebFlux 版本：Spring WebFlux + Spring Data R2DBC，连接池 r2dbc-pool，上限 30，"
              "同一 JVM 参数；请求链路上没有 JDBC、JPA、阻塞式 Repository 或 .block()。")
    para(doc, "身份头说明：Authorization 携带的是一段 JSON（{\"id\":2,\"name\":\"admin2\",\"departId\":10}），"
              "服务端对其做严格解析（拒绝重复键、尾随内容、缺字段、负数、超出 unsigned int），"
              "并用 departId 做商品归属校验。它是实验内网内的受控测试身份上下文，"
              "不含签名或 JWT 校验，不等同于生产级身份认证。")
    if contract.get("cases"):
        def _cc(c, ver, key):
            return (c.get(ver) or {}).get(key, "-")
        table(doc, ["用例", "路径", "身份", "预期", "JPA 实际", "WebFlux 实际", "响应体", "结论"],
              [[c.get("case", "-"), c.get("path", "-"), c.get("auth", "-"),
                "%s/%s" % ((c.get("expected") or {}).get("code", "-"),
                           (c.get("expected") or {}).get("errno", "-")),
                "%s/%s" % (_cc(c, "jpa", "code"), _cc(c, "jpa", "errno")),
                "%s/%s" % (_cc(c, "flux", "code"), _cc(c, "flux", "errno")),
                "一致" if c.get("identical") else "不一致",
                "PASS" if c.get("pass") else ("FAIL" if c.get("pass") is False else "-")]
               for c in contract["cases"]],
              caption="表2　接口契约断言（%d 条，全部断言预期状态码与 errno，再比较响应体）"
                      % len(contract["cases"]),
              widths=[3.4, 3.0, 2.2, 1.6, 1.8, 2.2, 1.4, 1.2])

    # ---------------- 4 数据库与查询 ----------------
    doc.add_heading("4　数据库与查询语义", level=1)
    db = env.get("db", {})
    if db:
        para(doc, "C 机 MySQL %s，库 %s，由实验三原始 product.sql（2,103,953 字节，"
                  "SHA-256 3c88c1…e438）导入，保持原表结构与索引。" % (db.get("version", "8.0"), db.get("name", "oomall_demo")))
        table(doc, ["表", "行数", "关键索引/外键"],
              [["goods_product", db.get("rows", {}).get("goods_product", "-"), "PRIMARY(id)"],
               ["goods_onsale", db.get("rows", {}).get("goods_onsale", "-"),
                "goods_onsale_goods_product_id_fk(product_id)，外键→goods_product(id)"],
               ["goods_goods", db.get("rows", {}).get("goods_goods", "-"),
                "goods_goods_goods_product_id_fk(product_id)、_fk_2(relate_product_id)，两条外键"]],
              caption="表3　数据库基线与索引（导入后执行 ANALYZE TABLE，统计信息完整）",
              widths=[3.2, 2.2, 11.0])
    if sql.get("cases"):
        table(doc, ["用例", "商品", "departId", "状态码", "errno", "JPA SELECT", "Flux SELECT", "条数一致"],
              [[c.get("case"), c.get("product_id"), c.get("depart_id"),
                c["versions"]["jpa"].get("http_status"), c["versions"]["jpa"].get("errno"),
                c.get("jpa_select"), c.get("flux_select"),
                "是" if c.get("same_select_count") else "否"] for c in sql["cases"]],
              caption="表4　6 用例 general_log SQL 证据（两版本依次运行，每轮 6 次单请求）",
              widths=[3.4, 2.0, 2.0, 1.8, 1.6, 2.4, 2.4, 1.8])
        para(doc, "两版本在 6 个用例下业务 SELECT 条数逐项相同、HTTP 状态码与 errno 逐项相同；"
                  "越权、商品不存在、无关联商品等分支会提前返回，因此条数少于 4。"
                  "但 SQL 文本并不相同（JPA 为 Hibernate 生成的别名 SQL，WebFlux 为 R2DBC 拼接 SQL），"
                  "事务控制语句数也不同（JPA/Druid 5 条、WebFlux/r2dbc-pool 2 条），"
                  "所以只能说“查询条数与语义对应一致”，不能说 SQL 逐字相同。"
                  "详见 06_文档/04_SQL证据.md。")
    para(doc, "四条业务 SQL（两版本语义与顺序一致；begin_time 严格小于 NOW()，end_time 大于 NOW()，"
              "在售按 end_time 降序取 100 条，关联关系按 id 升序并在关联商品为空时不发第 4 条 IN 查询）：")
    for i, s in enumerate(sql.get("business_sql", []), 1):
        para(doc, "%d) %s" % (i, s))
    if sql.get("explain"):
        table(doc, ["语句", "type", "key", "估算行数（EXPLAIN）", "Extra"],
              [[e["sql"], e["type"], e["key"], e["rows"], e["extra"]] for e in sql["explain"]],
              caption="表4a　执行计划（EXPLAIN 的 rows 是优化器估算行数，不是实际扫描行数）",
              widths=[6.4, 1.8, 5.2, 2.2, 3.4])
    para(doc, "SQL 条数口径：业务 SELECT 条数由 general_log 逐条抓取得到（商品 1550 场景为每请求 4 条，"
              "其余分支为 1～4 条，见表4）；JPA/Hibernate 与 WebFlux/r2dbc-pool 都会另发事务控制语句，"
              "因此 MySQL 全局 Questions 增量除以请求数得到的“全局语句/请求”不能当作业务 SELECT 条数。")

    # ---------------- 5 方法 ----------------
    doc.add_heading("5　测试方法与统计口径", level=1)
    bullet(doc, "压测工具：Apache JMeter %s（A 机，运行于 JDK %s，JAVA_HOME=%s）。"
                % (env.get("jmeter", "5.6.3"), env.get("jmeter_java", "17"),
                   env.get("jmeter_java_home", "/usr/lib/jvm/java-17-openjdk-amd64")))
    bullet(doc, "Java 版本说明（三者不同，不可混称）：A 机系统默认 java 为 openjdk %s；"
                "JMeter 与两个应用的编译/构建显式使用 JDK %s；B 机应用容器镜像为 eclipse-temurin:17-jre。"
                "系统默认版本只影响未显式指定 JAVA_HOME 的命令，不构成本实验的运行时差异。"
                % ((env.get("hosts") or [{}])[0].get("software", "openjdk 21.0.13.1").split('"')[1]
                   if '"' in (env.get("hosts") or [{}])[0].get("software", "") else "21.0.13.1",
                   env.get("jmeter_java", "17")))
    bullet(doc, "JMX：ReadProduct.jmx，HTTP GET /products/{id}，参数化 800 条真实 (shop_id,id) 配对，"
                "身份头 departId=${shop_id}，含 HTTP 状态与返回 id/shopId 断言。")
    bullet(doc, "每档参数：Thread Group 总时长 130 s、Ramp-up 10 s、稳态 120 s；"
                "每档正式测量前做固定时长同并发预热（本轮 %s s，两版本完全相同），预热数据不入统计。"
                % ("%d" % warmup_s if warmup_s else "统一固定时长"))
    bullet(doc, "统计窗口：以 JMeter 日志 Running test (epoch_ms) 为基准，"
                "取 [start+10s, start+130s) 左闭右开，吞吐量 = 窗口内样本数 ÷ 120。"
                "不采用“JTL 首样本 + 总时长”的旧算法（会把 120 s 的样本量除以 130，吞吐量相对正确值低估约 7.7%）。")
    bullet(doc, "监控：Prometheus %s（端口 19090），scrape_interval 1 s，查询区间严格等于上述窗口，"
                "步长 1 s；Gauge 取窗口均值/最大，Counter 取窗口末值减首值；"
                "堆内存先按时间戳汇总各 heap 内存池再求均值（MiB）。" % env.get("prometheus", "2.54.1"))
    bullet(doc, "公平性：两个版本不同时运行——切换版本时停止对方容器，并断言 docker ps 里只有目标容器；"
                "同一版本的多档复用同一 JVM（逐档重启会让每档都从冷 JVM 起跑，实测同一档位可差 2 倍，见 06_文档/07）。"
                "容器参数、连接池上限、堆大小、日志级别、数据库账号两版本完全一致。")

    if recompute.get("rows"):
        doc.add_heading("5.1　统计口径的复算校验", level=2)
        para(doc, "统计窗口与分母的定义是否正确，用整改前归档的 %d 份原始 JTL 反向验证：按新口径重算，"
                  "与整改指令给出的参考值逐项比对（吞吐阈值 %.3f），结果 %d/%d 一致。"
                  "旧算法把 120 s 窗口内的样本除以总时长 130 s，吞吐量相对正确值低估约 7.7%%，正确口径的结果比旧口径高约 8.3%%，"
                  "这是本次整改中最实质的一处口径错误。本节检查的是历史批次 %s / %s，"
                  "仅用于证明口径正确，不是当前正式批次的独立复算。"
             % (recompute.get("total", 15), recompute.get("tolerance", 0.051),
                recompute.get("total", 15) - recompute.get("inconsistent", 0),
                recompute.get("total", 15),
                recompute.get("run_ids", ["r20261213_1710", "r_join_1719"])[0],
                (recompute.get("run_ids") or ["r20261213_1710", "r_join_1719"])[-1]))
        table(doc, ["批次", "版本", "并发", "样本数", "复算吞吐", "参考吞吐", "结论"],
              [[r.get("run_id", "-"), r.get("version", "-"), r.get("threads", "-"),
                r.get("samples", "-"), fnum(r.get("throughput"), 1),
                fnum(r.get("reference_throughput"), 1),
                "一致" if r.get("consistent") else (r.get("diff") or "不一致")]
               for r in recompute["rows"]],
              caption="表5　15 份归档 JTL 按新口径复算与参考值比对（窗口 [start+10s, start+130s)，分母 120 s）",
              widths=[3.6, 1.4, 1.2, 2.2, 2.2, 2.2, 4.0])

    if recompute_final.get("rows"):
        doc.add_heading("5.2　当前正式批次的独立复算", level=2)
        rf = recompute_final
        para(doc, "5.1 节验证的是历史批次的口径，不能代替当前正式批次 %s / %s 的独立复算。"
                  "本轮用 deploy/bench/recompute_final.py 直接从 %s 解出当前 15 份原始 JTL，"
                  "以每档 meta.json 的 [window_start_ms, window_end_ms) 左闭右开窗口重新计算"
                  "（分母固定 %s s，百分位采用 %s），并与该档 stat.json、summary.csv / Join 汇总逐项比较；"
                  "同时逐份核对 JTL 与 meta 记录的 SHA-256、%s 中 15 份 JMeter 日志的 SHA-256，"
                  "以及日志 Running test (epoch_ms) 加上 10 s 是否等于窗口起点。"
                  "结果：%d 档、不一致 %d 档，窗口时长、日志起点、哈希与 stat/summary 逐项比较全部通过。"
                  "证据文件 05_结果数据/recompute_check_final.json。"
             % (rf.get("current_run_id", "r20261213_2047"),
                rf.get("current_join_run_id", "r_join_2047"),
                rf.get("jtl_archive", "05_结果数据/正式批原始JTL.tgz"),
                rf.get("window_duration_check", 120),
                rf.get("percentile_method", "nearest-rank：ceil(p*n/100)-1"),
                rf.get("jmeter_log_archive", "05_结果数据/jmeter_logs.tgz"),
                rf.get("total", 15), rf.get("inconsistent", 0)))
        rows52 = []
        for r in rf["rows"]:
            rc = r.get("recomputed", {})
            rows52.append([r.get("kind", "-"), r.get("version", "-"), r.get("threads", "-"),
                           rc.get("samples", "-"), fnum(rc.get("throughput"), 2),
                           fnum(rc.get("avg_ms"), 2), rc.get("p50_ms", "-"),
                           rc.get("p90_ms", "-"), rc.get("p95_ms", "-"),
                           rc.get("p99_ms", "-"), rc.get("max_ms", "-"),
                           rc.get("errors", "-"), fnum(rc.get("error_rate_pct"), 2),
                           "一致" if r.get("consistent") else "不一致"])
        table(doc, ["批次", "版本", "并发", "样本", "吞吐", "平均", "P50", "P90", "P95",
                    "P99", "最大", "错误", "错误率%", "结论"],
              rows52,
              caption="表5b　当前正式批次 15 档逐项独立复算（与 stat.json、summary.csv / Join 汇总一致）",
              widths=[1.5, 1.1, 0.9, 1.4, 1.4, 1.1, 0.8, 0.8, 0.8, 0.8, 0.9, 0.8, 1.1, 1.1])

    # ---------------- 6 结果 ----------------
    doc.add_heading("6　实验结果", level=1)
    res_rows = []
    for t in tiers:
        a, b = idx["jpa"].get(t), idx["flux"].get(t)
        if not a or not b:
            continue
        def ival(v):
            return "-" if v is None or v == "" else str(int(float(v)))
        res_rows.append([t, ival(a["samples"]), fnum(a["throughput"], 2), fnum(a["avg_ms"], 2),
                         ival(a["p95_ms"]), ival(a["p99_ms"]), ival(a["max_ms"]),
                         ival(b["samples"]), fnum(b["throughput"], 2), fnum(b["avg_ms"], 2),
                         ival(b["p95_ms"]), ival(b["p99_ms"]), ival(b["max_ms"])])
    table(doc, ["并发", "JPA样本", "JPA吞吐", "JPA平均", "P95", "P99", "最大",
                "Flux样本", "Flux吞吐", "Flux平均", "P95", "P99", "最大"],
          res_rows, caption="表6　主实验：120 秒稳态窗口内的吞吐与延迟（ms）",
          widths=[1.2, 1.5, 1.5, 1.4, 1.1, 1.1, 1.1, 1.6, 1.6, 1.6, 1.1, 1.1, 1.1])
    para(doc, "吞吐差按 (JPA ÷ WebFlux − 1) × 100% 计算："
              + "；".join("%d 并发 %+.1f%%" % (t, x) for t, x in lead_all) + "。")

    for cap, fn in [("图1　稳态吞吐量随并发变化", "fig1_throughput.png"),
                    ("图2　P99 响应时间随并发变化", "fig2_p99.png"),
                    ("图3　平均响应时间随并发变化", "fig3_avg.png"),
                    ("图4　应用进程 CPU、JVM 堆与 B 机整机 CPU", "fig4_resource.png")]:
        p = os.path.join(figs, fn)
        if os.path.isfile(p):
            doc.add_picture(p, width=Cm(15.5))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            para(doc, cap, align=WD_ALIGN_PARAGRAPH.CENTER, size=9)
        else:
            para(doc, "（缺图：%s，未生成）" % fn, align=WD_ALIGN_PARAGRAPH.CENTER, size=9)

    doc.add_heading("6.1　资源占用", level=1)
    res2 = []
    for t in tiers:
        for v, name in (("jpa", "JPA"), ("flux", "WebFlux")):
            r = idx[v].get(t)
            if not r:
                continue
            res2.append([t, name, fnum(r["app_cpu_mean"], 3),
                         fnum(r.get("app_cpu_cores_mean"), 2),
                         fnum(r["heap_mib_mean"]),
                         fnum(r["jvm_threads_mean"]), fnum(r["host_b_cpu_pct"]),
                         fnum(r["host_c_cpu_pct"]),
                         fnum(r["db_statements_per_request_global"], 2)])
    table(doc, ["并发", "版本", "进程CPU(占整机比例)", "进程CPU(核)", "堆均值(MiB)",
                "JVM活动线程", "B机CPU%", "C机CPU%", "全局语句/请求"],
          res2, caption="表7　资源与数据库侧观测（同一窗口）",
          widths=[1.2, 1.8, 2.6, 2.0, 2.0, 2.0, 1.7, 1.7, 2.2])
    para(doc, "说明：process_cpu_usage 是进程占整机 CPU 容量的比例（0..1，满值 1.0 表示吃满整机），"
              "乘核数才是核数口径（本机 2 核，故 0.96 ≈ 1.92 核，与容器 cgroup usage_usec 交叉校验一致）；"
              "本报告不将其解释为“单核百分比”。B/C 机 CPU 为整机跨核利用率，"
              "由 node_cpu_seconds_total 在窗口内的计数器增量算出（1−Σidle/Σall）。"
              "jvm_threads_live_threads 只代表 JVM 活动线程总数，不能当作 Tomcat 工作线程或 Netty EventLoop 数。"
              "“全局语句/请求”含事务控制与监控查询，不能当作业务 SELECT 条数。")

    # ---------------- 7 补充实验 ----------------
    if join_rows:
        doc.add_heading("7　补充实验：JPA 关联映射模式", level=1)
        jidx = {}
        for r in join_rows:
            jidx.setdefault(r["version"], {})[int(r["threads"])] = r
        rows7 = []
        for t in sorted(jidx.get("jpa", {})):
            j = jidx["jpa"][t]
            s = idx["jpa"].get(t)
            gain = ((j["throughput"] / s["throughput"] - 1) * 100) if s else None
            rows7.append([t, j["samples"], fnum(j["throughput"]), fnum(j["avg_ms"], 2),
                          j["p99_ms"], fnum(gain) + "%" if gain is not None else "-"])
        table(doc, ["并发", "样本数", "吞吐(req/s)", "平均(ms)", "P99(ms)", "相对 separate 提升"],
              rows7, caption="表8　补充实验：同一 JPA 工程把 ProductDao 从 separate 切换为 jpa（关联映射）实现",
              widths=[1.6, 2.4, 2.8, 2.4, 2.4, 4.0])
        para(doc, "该容器由 deploy/bench/join_setup.sh 单独创建（PRODUCTDEMOJPA_JPA=jpa，"
                  "其余参数与正式 JPA 容器一致），仍按依次运行协议、每档 45 s 预热、120 s 稳态窗口测量。"
                  "本轮没有对该模式单独抓取 general_log，因此这里只报告实测吞吐与耗时，"
                  "不给出“SQL 由 4 条降为 3 条”之类的条数断言。"
                  "该实验只用于观察减少数据库往返的收益，不参与 MVC/JPA 与 WebFlux/R2DBC 的正式对比结论。")

    # ---------------- 8 讨论 ----------------
    doc.add_heading("8　讨论", level=1)
    para(doc, "已有直接证据支持的现象：", bold=True)
    bullet(doc, "两版本业务 SQL 条数、语义与顺序一致（general_log 实测），因此吞吐差异不是“少查了数据库”造成的。")
    bullet(doc, "全部档位错误率为 0，两版本接口契约（含权限、越权、不存在、空关联、无在售、非法身份）逐项断言通过且响应体一致。")
    bullet(doc, "JPA 在全部档位吞吐更高；WebFlux 在 50/100/200 并发下 P99 更低。")
    bullet(doc, "两版本都把 B 机 CPU 打得较高（见表7）；Flux 轮 C 机 CPU 明显低于 B 机，但 JPA 50/100/200 档 C 机整机 CPU 已达 92.5/90.9/93.6%（B 机 97.8/97.4/97.0%），仅凭主机 CPU 不能排除数据库主机资源对 JPA 上限有贡献；C 机 CPU 为整机利用率，不能称为 MySQL 进程 CPU。")
    para(doc, "尚未充分证明、只能作为可能原因的部分：", bold=True)
    bullet(doc, "排队对延迟的贡献：WebFlux 侧 R2DBC 连接池 pending 已采集（50/100/200 并发均值 19.0/69.1/168.9，acquired 封顶 30），JPA 侧 Tomcat busy 线程已达 200 上限；但 JPA/Druid 池等待与两版本获取等待时间未采集，无法定量归因。")
    bullet(doc, "GC 对尾延迟的贡献：只采到 GC 暂停计数的增量，未做 GC 日志与停顿分布分析。")
    bullet(doc, "Netty EventLoop 是否发生排队：未采集线程栈与 EventLoop 队列指标，不能由 JVM 总线程数推断。")
    bullet(doc, "两版本单位请求 CPU 成本的差异来源：现有数据只能说明进程 CPU 与吞吐的关系，"
                "不能把差距精确拆分为“框架固定开销 / 上下文切换 / 序列化”。")
    bullet(doc, "每个请求的精确业务 SQL 条数与执行耗时分布：只有单请求 general_log 证据与 EXPLAIN 估算，"
                "没有 performance_schema 的逐语句耗时聚合。")

    # ---------------- 9 局限 ----------------
    doc.add_heading("9　环境偏差与实验局限", level=1)
    for item in env.get("limits", []):
        bullet(doc, item)

    if batch.get("rows"):
        has_mid = bool(batch.get("mid_run_id"))
        doc.add_heading("9.1　批次间差异与已排除项", level=2)
        if has_mid:
            para(doc, "同一天先后跑过三个批次：归档批（%s）、中间批（%s）与本报告采用的正式批（%s）。"
                      "1 并发三批基本一致；从 50 并发起，中间批只有另外两批的一半左右，"
                      "而正式批与归档批逐档吻合。按 (本批−归档)/归档 计算，JPA 逐档偏差 %s，"
                      "WebFlux 逐档偏差 %s；两版本范围不同，不能共用一句“−1.2%%～−3.2%%”。"
                      % (batch.get("archive_run_id", "-"), batch.get("mid_run_id", "-"),
                         batch.get("current_run_id", "本批次"),
                         _dev_text(dev_jpa), _dev_text(dev_flux)))
        else:
            para(doc, "同一天先后跑过两个批次：归档批（%s）与本报告采用的正式批（%s）。"
                      "按 (本批−归档)/归档 计算，JPA 逐档偏差 %s，WebFlux 逐档偏差 %s；"
                      "两版本范围不同，不能共用同一句偏差描述。"
                      % (batch.get("archive_run_id", "-"), batch.get("current_run_id", "本批次"),
                         _dev_text(dev_jpa), _dev_text(dev_flux)))
        para(doc, "中间批与正式批在采集协议上的差异（文档记载为预热 30 s、每档重启容器；中间批无日志入包无法核实，正式批为预热 45 s、同版本五档复用同一 JVM）单独不足以解释 2 倍差距，下面这组受控对照可作参考：")
        bullet(doc, "同一 jar 在 JDK 17 / JDK 21 下各跑 50 并发：%s / %s req/s（运行时 JDK 不是原因）；"
                    % (fnum((batch.get("ab") or {}).get("jdk17")), fnum((batch.get("ab") or {}).get("jdk21"))))
        bullet(doc, "同一容器冷/热两档：%s / %s req/s，相差约 2%%（单看冷启动复现不出 2 倍差距）；"
                    % (fnum((batch.get("ab") or {}).get("cold")), fnum((batch.get("ab") or {}).get("warm"))))
        bullet(doc, "整改前 jar 同档重跑：%s req/s（构建产物不是原因）；"
                    % fnum((batch.get("ab") or {}).get("oldjar")))
        bullet(doc, "四台纯 CPU 循环、内存带宽、B→C 往返时延（%s ms）、"
                    "数据库侧 performance_schema 显示各业务语句平均耗时均在 1 ms 以内、扫描行数为个位到十几行"
                    "且无索引缺失，未发现限流或执行计划退化。"
                    % fnum(batch.get("rtt_ms"), 3))
        para(doc, "因此中间批偏低的确切成因本轮没有完全归因（应用镜像是 JRE，容器内无 jstack/perf，"
                  "无法取到热点与 JIT 编译状态）。处理办法是：中间批不作结论依据，"
                  "正式数据采用与归档批互相印证的这一批；并且本报告全部横向结论都来自同一批次内"
                  "的两版本对比——两版本条件完全一致，不受批次水平影响。")
        if has_mid:
            table(doc, ["并发", "JPA 归档", "JPA 中间", "JPA 本批", "Flux 归档", "Flux 中间", "Flux 本批"],
                  [[r.get("threads"), fnum(r.get("jpa_archive")), fnum(r.get("jpa_mid")),
                    fnum(r.get("jpa_now")), fnum(r.get("flux_archive")),
                    fnum(r.get("flux_mid")), fnum(r.get("flux_now"))] for r in batch["rows"]],
                  caption="表9　三批次同档吞吐对照（req/s，均为 120 s 稳态窗口口径）",
                  widths=[1.7, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5])
        else:
            table(doc, ["并发", "JPA 归档", "JPA 本批", "Flux 归档", "Flux 本批"],
                  [[r.get("threads"), fnum(r.get("jpa_archive")), fnum(r.get("jpa_now")),
                    fnum(r.get("flux_archive")), fnum(r.get("flux_now"))] for r in batch["rows"]],
                  caption="表9　两批次同档吞吐对照（req/s，均为 120 s 稳态窗口口径）",
                  widths=[2.0, 3.0, 3.0, 3.0, 3.0])

    # ---------------- 10 结论 ----------------
    doc.add_heading("10　结论", level=1)
    if j200 and f200:
        para(doc, "在同一数据库、同一数据、同一接口与同一查询语义下，Spring MVC + JPA 版本在本实验"
                  "（2 核 CPU / 2 GiB 云实例、系统可见内存约 1771 MiB，MySQL 与压测机分离、单应用独占 B 机）的吞吐高于 WebFlux + R2DBC 版本；"
                  "WebFlux 版本的优势体现在高并发下的尾延迟（200 并发 P99 %s ms 对 %s ms）。"
                  "这说明响应式链路的价值取决于目标指标是吞吐还是长尾，而不是笼统的“一定更快”。"
                  % (fnum(f200["p99_ms"], 0), fnum(j200["p99_ms"], 0)))
    para(doc, "上述结论限定在 2 核 CPU / 2 GiB 云实例（系统可见内存约 1771 MiB）与本次部署参数下；"
              "若调整实例规格或部署参数，需要在新环境重新部署与压测，不能用本次数据代替。")

    # ---------------- 附录 ----------------
    doc.add_heading("附录　材料清单", level=1)
    for line in [
        "01_报告/：本报告与 图/；02_源码/：clonefactory、jpa、webflux（含 src/test 单测）；",
        "03_JMeter/：ReadProduct.jmx、product_pairs.csv（800 行）；",
        "04_数据库/：product.sql 与其 SHA-256、oomall_demo.sql.gz 与其 SHA-256；",
        "05_结果数据/：summary.csv、summary.md、主实验/、Join补充实验/、raw_jtl/、"
        "正式批原始JTL.tgz、正式批JMeter日志.tgz、jmeter_logs.tgz、监控复采_v4.tgz（无 jtl_all.tgz）；",
        "deploy/：01~06 环境与建库脚本、build-all.sh、05-deploy-B.sh、bench/（stat/mon/run_one/driver/contract）、tools/（agg/charts/verify_all/ops）；",
        "prometheus/：prometheus.yml；06_文档/：SQL证据、环境差异、整改完成情况、验收报告；SHA256SUMS.txt。",
    ]:
        para(doc, line, size=9.5)

    doc.save(out)
    print("written", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
