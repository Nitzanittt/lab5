#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""实验五 全链路自检（vFinal 最后一轮整改版，只读 + 可注入模拟）

用法（本地 Windows / Linux 均可）：
    export LAB5_PWD_FILE=~/.lab5/cred   LAB5_KNOWN_HOSTS=~/.ssh/lab5_known_hosts
    export MYSQL_ROOT_PASS=...          # 数据库结构门禁需要
    export RUN_ID=r20261213_2047        # 当前正式批次；契约证据必须属于它
    python deploy/tools/verify_all.py [--root <包根>]

模拟测试（vFinal 第 10 / 16.6 节）：
    LAB5_SIM_FILE=/path/to/sim.json python deploy/tools/verify_all.py --root <包根>
    sim.json 只提供只读命令的模拟输出，不启动/停止容器、不改数据库、不触发压测；
    由 deploy/tools/tests/test_verify_all_sim.py 构造 15 个场景并保存真实输出。

状态分级：PASS / DEVIATION / BLOCKED / NOT_RUN / FAIL，逐项给出证据路径。

整改要点：
  * A：系统默认 java 仅记录环境信息（实测 21.0.13.1），JDK17 显式路径与 Maven/JMeter
        显式 JAVA_HOME 下必须真实返回 17 / 3.6.3 / 5.6.3；Git 可执行；不用 || true
  * B：识别 lab5-jpa / lab5-jpa-join / lab5-flux 三容器；三者同一时刻最多一个运行；
        只测当前运行版本；Join 按 lab5-jpa job 的 8081 检查；无应用时接口 NOT_RUN；
        B 状态读取失败 → BLOCKED，不得当作"无应用运行"
  * 契约：读取 contract.json 校验 run_id、14 例、pass、状态码/errno、响应哈希、
          identical/all_pass/failed_cases/sequential；旧 run_id 不用于当前验收
  * C：口令经 stdin 写入容器内 600 权限 option file，绝不拼进 mysql -p；成功失败都清理
  * D：预期 7 个 target 集合与实际集合比较；四 node + MySQL 必 UP；
        当前运行应用（含 Join 占用 lab5-jpa）必 UP；未运行应用 DOWN 属预期；
        不要求 7/7 全 UP
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ops  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if "--root" in sys.argv:
    ROOT = sys.argv[sys.argv.index("--root") + 1]
ROOT_PASS = os.environ.get("MYSQL_ROOT_PASS", "")
RUN_ID = os.environ.get("RUN_ID", "r20261213_2047")
AUTH = '{"id":2,"name":"a","departId":0}'
JMETER_HOME = "/opt/apache-jmeter-5.6.3"
JAVA17 = "/usr/lib/jvm/java-17-openjdk-amd64"
MYSQL_CNF = "/root/.lab5-verify-my.cnf"

# 预期 Prometheus target 集合（vFinal 6.1：7 个，Join 不新增第 8 个）
EXPECT_NODE_HOSTS = ("A-compiler", "B-app", "C-db", "D-monitor")
EXPECT_APP_JOBS = ("lab5-jpa", "lab5-flux")
EXPECT_JOBS = ("node", "lab5-jpa", "lab5-flux", "lab5-mysql")
# 运行容器 -> (业务模式, 端口, Prometheus job)
RUN_MAP = {
    "lab5-jpa":      ("JPA separate", 8081, "lab5-jpa"),
    "lab5-jpa-join": ("JPA Join",     8081, "lab5-jpa"),
    "lab5-flux":     ("WebFlux R2DBC", 8082, "lab5-flux"),
}

STATES = ("PASS", "DEVIATION", "BLOCKED", "NOT_RUN", "FAIL")
results = []

# ---------------------------------------------------------------- 模拟注入（只读）
SIM = None
SIM_FILE = os.environ.get("LAB5_SIM_FILE")
if SIM_FILE and os.path.isfile(SIM_FILE):
    with open(SIM_FILE, encoding="utf-8") as f:
        SIM = json.load(f)


class SimRunner(object):
    """按只读命令返回预置输出；不接触任何真实服务器。"""

    def __init__(self, sim):
        self.sim = sim

    def run(self, host, cmd, timeout=120):
        s = self.sim or {}
        if host == "A":
            a = s.get("A", {})
            if "java -version 2>&1 | head -1" in cmd:
                return 0, a.get("java_default", ""), ""
            if JAVA17 + "/bin/java" in cmd:
                return _rc(a, "java17"), a.get("java17", ""), ""
            if "mvn -version" in cmd:
                return _rc(a, "mvn"), a.get("mvn", ""), ""
            if JMETER_HOME + "/bin/jmeter" in cmd:
                return _rc(a, "jmeter"), a.get("jmeter", ""), ""
            if "git --version" in cmd:
                return _rc(a, "git"), a.get("git", ""), ""
            return 0, "", ""
        if host == "B":
            b = s.get("B", {})
            if b.get("read_fail"):
                return 1, "", "simulated B read failure"
            if "docker ps -a --format" in cmd:
                return 0, "".join("%s %s\n" % (k, v) for k, v in
                                  (b.get("containers") or {}).items()), ""
            m = re.search(r"http://127\.0\.0\.1:(\d+)/", cmd)
            if m:
                port = m.group(1)
                if "actuator/health" in cmd:
                    v = (b.get("health") or {}).get(port, "000")
                    return (0 if v == "200" else 7), v, ""
                if "Authorization" in cmd:
                    v = (b.get("auth") or {}).get(port, "0")
                    return (0 if "HTTP_CODE:200" in v or (v.isdigit() and int(v) > 0) else 7), v, ""
                v = (b.get("noauth") or {}).get(port, "000")
                return (0 if v.isdigit() else 7), v, ""
            return 0, "", ""
        if host == "C":
            c = s.get("C", {})
            if "SELECT VERSION()" in cmd:
                return _rc(c, "mysql"), c.get("mysql", ""), ""
            return 0, "", ""
        if host == "D":
            d = s.get("D", {})
            if d.get("read_fail"):
                return 1, "", "simulated D read failure"
            if "api/v1/targets" in cmd:
                lines = ["STATUS=" + d.get("status", "success")]
                for t in (d.get("targets") or []):
                    lines.append("%s\t%s\t%s\t%s\t%s" % (
                        t.get("job"), t.get("instance", ""), t.get("health"),
                        t.get("host", ""), t.get("scrapeUrl", "")))
                return (0 if d.get("status", "success") == "success" else 1), "\n".join(lines), ""
            return 0, "", ""
        return 0, "", ""

    def client(self, host):
        raise RuntimeError("模拟模式不建立 SSH 连接")


def _rc(d, key):
    return 0 if d.get(key) else 1


def add(name, state, detail="", evidence=""):
    assert state in STATES, state
    results.append((name, state, detail, evidence))
    tail = ("  → " + detail) if detail else ""
    ev = ("  [证据 %s]" % evidence) if evidence else ""
    print("  [%-9s] %s%s%s" % (state, name, tail, ev))


def sh(host, cmd, timeout=120):
    if SIM is not None:
        return SimRunner(SIM).run(host, cmd, timeout=timeout)
    return ops.run(host, cmd, timeout=timeout)


def ansi(s):
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", s or "")


def mysql_option_file(host, docker, cnf, user, password):
    """口令经 stdin 写入容器内 600 权限 option file，不进入任何命令行参数。"""
    if SIM is not None:
        return not (SIM.get("C", {}).get("option_write_fail")), ""
    c, j = ops.client(host)
    try:
        cmd = "docker exec -i %s sh -c 'umask 077; cat > %s' && docker exec %s chmod 600 %s" % (
            docker, cnf, docker, cnf)
        stdin, stdout, stderr = c.exec_command(cmd, timeout=60)
        stdin.write("[client]\nuser=%s\npassword=%s\n" % (user, password))
        stdin.flush()
        stdin.channel.shutdown_write()
        rc = stdout.channel.recv_exit_status()
        if rc != 0:
            return False, ansi(stderr.read().decode("utf-8", "replace"))[:200]
        return True, ""
    finally:
        c.close()
        if j:
            j.close()


# ---------------------------------------------------------------- A
def check_A():
    print("== A 压力机：工具链（系统默认 Java 只记录，构建/JMeter 显式 JDK17） ==")
    rc, o, e = sh("A", "java -version 2>&1 | head -1")
    default = ansi(o).strip()
    add("A 系统默认 Java 版本（环境信息，不作失败条件）",
        "PASS" if rc == 0 and default else "BLOCKED",
        default or "未取到", "00_环境证据/lab5-env-A.txt")
    checks = [
        ("JDK17 显式路径 java -version",
         "%s/bin/java -version 2>&1" % JAVA17, r'version "17'),
        ("Maven 3.6.3（显式 JAVA_HOME=JDK17）",
         "JAVA_HOME=%s PATH=%s/bin:$PATH mvn -version 2>&1" % (JAVA17, JAVA17),
         r"Apache Maven 3\.6\.3"),
        ("JMeter 5.6.3（显式 JAVA_HOME=JDK17）",
         "JAVA_HOME=%s PATH=%s/bin:$PATH %s/bin/jmeter --version 2>&1"
         % (JAVA17, JAVA17, JMETER_HOME), r"5\.6\.3"),
        ("git 可执行", "git --version 2>&1", r"git version"),
    ]
    for name, cmd, pat in checks:
        rc, o, e = sh("A", cmd)
        out = ansi(o + e).strip()
        ok = rc == 0 and re.search(pat, out) is not None
        add("A " + name, "PASS" if ok else "FAIL",
            ("rc=%d, %s" % (rc, out.splitlines()[0] if out else "无输出")),
            "00_环境证据/lab5-env-A.txt")


# ---------------------------------------------------------------- B
def check_B():
    print("== B 应用机：依次运行协议（含 Join 容器） ==")
    rc, o, e = sh("B", "docker ps -a --format '{{.Names}} {{.State}}' | "
                       "grep -E 'lab5-(jpa|flux|jpa-join)\\b' | sort")
    if rc != 0:
        add("B 机状态读取", "BLOCKED", "docker ps -a 读取失败（rc=%d）：%s"
            % (rc, ansi(e).strip()[:120]), "00_环境证据/lab5-env-B.txt")
        return None
    existing = {}
    for line in o.splitlines():
        p = line.split()
        if len(p) == 2:
            existing[p[0]] = p[1]
    created = set(existing) >= {"lab5-jpa", "lab5-flux"}
    add("主实验两容器均已创建", "PASS" if created else "FAIL",
        " ".join("%s=%s" % (k, v) for k, v in sorted(existing.items())) or "无")
    running = [k for k, v in existing.items() if v == "running" and k in RUN_MAP]
    add("主 JPA / Join / WebFlux 同一时刻最多一个运行",
        "PASS" if len(running) <= 1 else "FAIL",
        ("运行中：" + "、".join(running)) if running else "当前 0 个应用在跑")

    if not running:
        for name in RUN_MAP:
            add("%s health / 接口检查" % name, "NOT_RUN", "当前无应用运行，接口检查未执行")
        return running

    cur = running[0]
    mode, port, job = RUN_MAP[cur]
    add("当前运行模式识别", "PASS", "%s → %s，端口 %d，Prometheus job %s" % (cur, mode, port, job),
        "deploy/bench/run_one.sh")
    for name in RUN_MAP:
        if name != cur:
            add("%s health / 接口检查" % name, "NOT_RUN",
                "本版本未运行（依次运行协议，属预期）")
    # 7.3：确认 curl 退出码、HTTP 状态码与响应内容，不只检查文件大小
    rc, o, e = sh("B", "curl -s -o /dev/null -w '%%{http_code}' --max-time 8 "
                       "http://127.0.0.1:%d/actuator/health" % port)
    add("%s health 200" % cur, "PASS" if rc == 0 and o.strip() == "200" else "FAIL",
        "rc=%d http=%s" % (rc, o.strip()))
    rc, o, e = sh("B", "curl -s -w '\\nHTTP_CODE:%%{http_code}' --max-time 10 "
                       "-H 'Authorization: %s' http://127.0.0.1:%d/products/1550"
                       % (AUTH, port))
    body = o.split("\nHTTP_CODE:")[0]
    code = o.split("\nHTTP_CODE:")[1].strip() if "\nHTTP_CODE:" in o else ""
    add("%s 带合法身份 GET /products/1550" % cur,
        "PASS" if rc == 0 and code == "200" and len(body.strip()) > 0 else "FAIL",
        "rc=%d http=%s 响应 %d 字节" % (rc, code, len(body.strip())))
    rc, o, e = sh("B", "curl -s -o /dev/null -w '%%{http_code}' --max-time 8 "
                       "http://127.0.0.1:%d/products/1550" % port)
    add("%s 无身份应 401" % cur, "PASS" if rc == 0 and o.strip() == "401" else "FAIL",
        "rc=%d http=%s" % (rc, o.strip()))
    return running


# ---------------------------------------------------------------- 契约
def check_contract():
    print("== 契约一致性：读取 14 例证据（不重新运行、不启动应用） ==")
    rel = os.path.join("05_结果数据", "主实验", RUN_ID, "contract.json")
    f = os.path.join(ROOT, rel)
    if not os.path.isfile(f):
        add("14 例契约逐项通过", "NOT_RUN", "当前 run_id=%s 无 contract.json" % RUN_ID, rel)
        return
    with open(f, encoding="utf-8") as fh:
        d = json.load(fh)
    if d.get("run_id") != RUN_ID:
        add("14 例契约逐项通过", "FAIL",
            "证据 run_id=%s 与当前 %s 不一致，不得用于当前验收" % (d.get("run_id"), RUN_ID), rel)
        return
    cases = d.get("cases") or []
    bad = []
    if len(cases) != 14:
        bad.append("用例数 %d≠14" % len(cases))
    if not d.get("sequential"):
        bad.append("非依次运行产生的证据")
    for c in cases:
        exp = c.get("expected") or {}
        a, b = c.get("jpa") or {}, c.get("flux") or {}
        if c.get("pass") is not True:
            bad.append("%s pass≠True" % c.get("case"))
        if a.get("code") != exp.get("code") or b.get("code") != exp.get("code"):
            bad.append("%s 状态码与预期不符" % c.get("case"))
        if a.get("errno") != exp.get("errno") or b.get("errno") != exp.get("errno"):
            bad.append("%s errno 与预期不符" % c.get("case"))
        if not a.get("sha256") or a.get("sha256") != b.get("sha256") or c.get("identical") is not True:
            bad.append("%s 响应哈希不一致" % c.get("case"))
    if d.get("all_pass") is not True or d.get("failed_cases"):
        bad.append("all_pass≠True 或 failed_cases 非空")
    add("14 例契约逐项通过（run_id 校验）",
        "PASS" if not bad else "FAIL",
        ("%d 例，逐项校验状态码/errno/响应哈希通过（读取已有证据，本轮未重新执行）" % len(cases))
        if not bad else "; ".join(bad[:5]),
        rel)


# ---------------------------------------------------------------- C
def check_C():
    print("== C 数据库：结构门禁（口令经 stdin option file） ==")
    if not ROOT_PASS:
        add("MySQL 结构门禁", "NOT_RUN", "未设置 MYSQL_ROOT_PASS，未执行数据库检查")
        return
    ok, err = mysql_option_file("C", "lab5-mysql", MYSQL_CNF, "root", ROOT_PASS)
    if not ok:
        add("MySQL root 认证（option file）", "FAIL", err)
        return
    add("MySQL root 认证（option file）", "PASS", "口令不进入命令行参数")
    q = ("docker exec lab5-mysql mysql --defaults-extra-file=%s -N -B -e "
         "\"SELECT VERSION(); SELECT COUNT(*) FROM oomall_demo.goods_product; "
         "SELECT COUNT(*) FROM oomall_demo.goods_onsale; SELECT COUNT(*) FROM oomall_demo.goods_goods; "
         "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA='oomall_demo' "
         "AND REFERENCED_TABLE_NAME IS NOT NULL; "
         "SELECT shop_id,free_threshold FROM oomall_demo.goods_product WHERE id=1550;\" 2>/dev/null" % MYSQL_CNF)
    try:
        rc, o, e = sh("C", q)
        lines = [x.strip() for x in o.strip().splitlines() if x.strip()]
        add("MySQL 8.0.46", "PASS" if rc == 0 and lines and lines[0].startswith("8.0") else "FAIL",
            lines[0] if lines else "?", "00_环境证据/env.json")
        add("三表行数 3912/3914/30660",
            "PASS" if lines[1:4] == ["3912", "3914", "30660"] else "FAIL",
            "/".join(lines[1:4]), "04_数据库/oomall_demo.sql.gz")
        add("外键 3 条", "PASS" if len(lines) > 4 and lines[4] == "3" else "FAIL",
            lines[4] if len(lines) > 4 else "?")
        add("商品1550 shop_id=10 free_threshold=0",
            "PASS" if len(lines) > 5 and lines[5].replace("\t", " ") == "10 0" else "FAIL",
            lines[5] if len(lines) > 5 else "?")
    finally:
        sh("C", "docker exec lab5-mysql rm -f %s" % MYSQL_CNF)  # 成功/失败都清理 option file
        if SIM is None:
            print("  [C-CLEANUP] 临时 option file 已清理")


# ---------------------------------------------------------------- D
def check_D(running, b_ok):
    print("== D 监控：预期 7 个 target 集合与实际集合比较 ==")
    cmd = ("curl -s --max-time 8 http://127.0.0.1:19090/api/v1/targets | python3 -c \""
           "import sys,json;d=json.load(sys.stdin);"
           "print('STATUS='+str(d.get('status')));"
           "a=d['data']['activeTargets'];"
           "[print('%s\\t%s\\t%s\\t%s\\t%s' % (t['labels'].get('job'), t['labels'].get('instance',''), "
           "t['health'], t['labels'].get('host',''), t['scrapeUrl'])) for t in a]\"")
    rc, o, e = sh("D", cmd)
    status, targets = "", []
    for line in o.splitlines():
        if line.startswith("STATUS="):
            status = line.split("=", 1)[1]
            continue
        p = line.split("\t")
        if len(p) >= 4:
            targets.append(dict(zip(("job", "instance", "health", "host", "scrapeUrl"),
                                    (p + [""] * 5)[:5])))
    if rc != 0 or status != "success" or not targets:
        add("7 个 target 集合完整性", "FAIL",
            "未取到有效 targets（rc=%d status=%s n=%d）" % (rc, status, len(targets)),
            "00_环境证据/prometheus.yml")
        return
    print("  %-12s %-24s %-6s %-12s %s" % ("job", "instance", "health", "host", "判定理由"))
    bad = []
    keys = [(t["job"], t["instance"]) for t in targets]
    dup = [k for k in set(keys) if keys.count(k) > 1]
    if dup:
        bad.append("重复 target：%s" % dup)
    jobs = set(t["job"] for t in targets)
    for j in EXPECT_JOBS:
        if j not in jobs:
            bad.append("缺 job %s" % j)
    extra = jobs - set(EXPECT_JOBS)
    if extra:
        bad.append("存在非手册 target（如 lab5-jpa-join）：%s" % sorted(extra))
    node_hosts = set(t["host"] for t in targets if t["job"] == "node")
    if node_hosts != set(EXPECT_NODE_HOSTS):
        bad.append("node host 集合 %s != %s" % (sorted(node_hosts), sorted(EXPECT_NODE_HOSTS)))
    if len(targets) != 7:
        bad.append("target 总数 %d != 7" % len(targets))
    # 当前运行的应用 job（Join 也占用 lab5-jpa）
    if running is None:
        add("B 机状态读取失败时的应用 target 判定", "BLOCKED",
            "不能假定『无应用运行』；应用 target 的 UP/DOWN 判定暂缓", "00_环境证据/lab5-env-B.txt")
        current_jobs = None
    else:
        current_jobs = set(RUN_MAP[c][2] for c in running)
    for t in targets:
        job, health, host = t["job"], t["health"], t["host"]
        if job == "node":
            need, reason = "up", "四台 node_exporter 必须 UP"
        elif job == "lab5-mysql":
            need, reason = "up", "MySQL exporter 必须 UP"
        elif job in EXPECT_APP_JOBS:
            if current_jobs is None:
                need, reason = None, "B 机状态读取失败，应用 target 判定 BLOCKED"
            elif job in current_jobs:
                need, reason = "up", "当前运行应用 target 必须 UP（Join 复用 lab5-jpa）"
            else:
                need, reason = None, "应用未运行，DOWN 属预期（依次运行）"
        else:
            need, reason = None, "非手册必需 target，仅记录"
        verdict = "OK" if (need is None or health == need) else "BAD"
        if verdict == "BAD":
            bad.append("%s/%s=%s（需 %s）" % (job, t["instance"], health, need))
        print("  %-12s %-24s %-6s %-12s %-8s %s"
              % (job, t["instance"], health, host, verdict, reason))
    add("target 集合完整性（7 个、无重复、4 node+MySQL 必 UP）",
        "PASS" if not bad else "FAIL",
        ("共 %d 个 target，预期集合与实际集合一致，逐项判定符合规则" % len(targets))
        if not bad else "; ".join(bad[:5]),
        "00_环境证据/prometheus.yml, 00_环境证据/lab5-env-D.txt")


def main():
    print("== 实验五全链路自检（run_id=%s%s）=="
          % (RUN_ID, "，LAB5_SIM_FILE 模拟只读" if SIM is not None else ""))
    running, b_ok = [], True
    for fn in (check_A, check_B, check_contract):
        try:
            if fn is check_B:
                running = check_B()
                b_ok = running is not None
            else:
                fn()
        except Exception as ex:
            add(fn.__name__, "BLOCKED", "%s: %s" % (type(ex).__name__, ex))
            if fn is check_B:
                running, b_ok = None, False
    try:
        check_C()
    except Exception as ex:
        add("check_C", "BLOCKED", "%s: %s" % (type(ex).__name__, ex))
    try:
        check_D(running, b_ok)
    except Exception as ex:
        add("check_D", "BLOCKED", "%s: %s" % (type(ex).__name__, ex))

    cnt = {s: sum(1 for _, st, _, _ in results if st == s) for s in STATES}
    print("\n== 汇总：%d 项  %s ==" % (len(results), "  ".join("%s %d" % (s, cnt[s]) for s in STATES)))
    for name, st, detail, _ in results:
        if st != "PASS":
            print("  %-9s %s  %s" % (st, name, detail[:150]))
    return 1 if cnt["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
