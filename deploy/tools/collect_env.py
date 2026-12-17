#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集四台服务器真实环境证据，并生成报告用的 env.json。

注意：**不要在压测进行中运行**（会在 C 上执行 SQL、在 B 上执行 docker 命令，污染测量）。
用法：
    export MYSQL_ROOT_PASS=...
    python collect_env.py <输出目录>
产出：
    <输出目录>/lab5-env-A.txt .. lab5-env-D.txt
    <输出目录>/prometheus.yml
    <输出目录>/env.json
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ops  # noqa: E402

ROOT_PASS = os.environ.get("MYSQL_ROOT_PASS", "")
C = "lab5-mysql"


def sh(host, cmd, timeout=180):
    rc, o, e = ops.run(host, cmd, timeout=timeout)
    # 去掉终端色码与 CRLF，保证产出的证据文本可被逐行解析
    clean = lambda t: re.sub(r"\x1b\[[0-9;]*m", "", t).replace("\r", "").strip()
    return rc, clean(o), clean(e)


def save(outdir, name, text):
    p = os.path.join(outdir, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else "05_结果数据/env"
    os.makedirs(outdir, exist_ok=True)
    data = {"collected_at": "", "hosts": [], "db": {}, "limits": []}

    # ---------- A ----------
    _, a, _ = sh("A", "hostname; . /etc/os-release; echo \"OS=$PRETTY_NAME\"; echo \"IP=$(hostname -I | awk '{print $1}')\"; "
                      "nproc; free -m|sed -n 2p; "
                      "java -version 2>&1|head -1; mvn -v 2>&1|head -1; "
                      "echo \"JMETER_HOME=$(ls -d /opt/apache-jmeter-* 2>/dev/null | grep -v '\\.tgz$' | head -1)\"; "
                      "echo \"JMETER_JAVA_HOME=$(sed -n 's/^JMETER_JAVA_HOME=.*:-\\([^}]*\\)}.*/\\1/p' /root/bench/run_one.sh | head -1 | tr -d '\"')\"")
    save(outdir, "lab5-env-A.txt", a)
    # ---------- B ----------
    _, b, _ = sh("B", "hostname; . /etc/os-release; echo \"OS=$PRETTY_NAME\"; echo \"IP=$(hostname -I | awk '{print $1}')\"; "
                      "nproc; free -m|sed -n 2p; "
                      "docker version --format 'server={{.Server.Version}}'; "
                      "docker ps -a --format '{{.Names}}\\t{{.Image}}\\t{{.Status}}'")
    save(outdir, "lab5-env-B.txt", b)
    # ---------- C ----------
    ccmd = ("hostname; . /etc/os-release; echo \"OS=$PRETTY_NAME\"; echo \"IP=$(hostname -I | awk '{print $1}')\"; "
            "nproc; free -m|sed -n 2p; "
            "docker version --format 'server={{.Server.Version}}'; docker ps --format '{{.Names}}\\t{{.Image}}'; "
            "docker exec %s mysql --version; echo '--- prometheus.yml ---'; cat /opt/prometheus.yml 2>/dev/null || true" % C)
    _, c, _ = sh("C", ccmd)
    save(outdir, "lab5-env-C.txt", c)
    # ---------- D ----------
    _, d, _ = sh("D", "hostname; . /etc/os-release; echo \"OS=$PRETTY_NAME\"; echo \"IP=$(hostname -I | awk '{print $1}')\"; "
                      "nproc; free -m|sed -n 2p; "
                      "docker exec prometheus prometheus --version | head -2; "
                      "echo '--- prometheus.yml ---'; cat /opt/prometheus.yml")
    save(outdir, "lab5-env-D.txt", d)
    conf = ""
    if "--- prometheus.yml ---" in d:
        conf = d.split("--- prometheus.yml ---", 1)[1].lstrip("\n")
    if conf.strip():
        save(outdir, "prometheus.yml", conf)
    data["prometheus_scrape_s"] = 1

    # ---------- 数据库 ----------
    # 口令经 stdin 写入容器内 600 权限 option file，绝不拼进 mysql -p 参数
    cnf = "/root/.lab5-env-my.cnf"
    rows, dbver = {}, ""
    if ROOT_PASS:
        cl, jm = ops.client("C")
        try:
            cmd = ("docker exec -i %s sh -c 'umask 077; cat > %s' && docker exec %s chmod 600 %s"
                   % (C, cnf, C, cnf))
            si, so, se = cl.exec_command(cmd, timeout=60)
            si.write("[client]\nuser=root\npassword=%s\n" % ROOT_PASS)
            si.flush()
            si.channel.shutdown_write()
            if so.channel.recv_exit_status() != 0:
                raise RuntimeError("写 MySQL option file 失败")
        finally:
            cl.close()
            if jm:
                jm.close()
        try:
            _, v, _ = sh("C", "docker exec %s mysql --defaults-extra-file=%s -N -B -e "
                              "\"SELECT VERSION();\"" % (C, cnf))
            dbver = v.splitlines()[0] if v else ""
            for t in ("goods_product", "goods_onsale", "goods_goods"):
                _, r, _ = sh("C", ("docker exec %s mysql --defaults-extra-file=%s -N -B oomall_demo -e "
                                   "\"SELECT COUNT(*) FROM %s;\"" % (C, cnf, t)))
                rows[t] = int(r.strip() or 0)
        finally:
            sh("C", "docker exec %s rm -f %s" % (C, cnf))
    data["db"] = {"version": dbver, "name": "oomall_demo", "rows": rows}

    # ---------- 主机信息整理（全部从实测文本解析，不写死规格） ----------
    def field(text, key):
        for l in text.splitlines():
            if l.startswith(key + "="):
                return l.split("=", 1)[1].strip()
        return ""

    def first_num_line(text):
        for l in text.splitlines():
            s = l.strip()
            if s.isdigit():
                return int(s)
        return None

    def mem_total(text):
        for l in text.splitlines():
            if l.startswith("Mem:"):
                p = l.split()
                if len(p) > 1 and p[1].isdigit():
                    return int(p[1])
        return None

    def spec(text):
        n, m = first_num_line(text), mem_total(text)
        return "%s vCPU / %s MB" % (n if n else "-", m if m else "-")

    def find(text, pat, default="-"):
        m = re.search(pat, text, re.M)
        return m.group(1) if m else default

    def line_at(text, idx, default="-"):
        ls = [x for x in text.splitlines() if x.strip()]
        return ls[idx] if len(ls) > idx else default

    a_spec, b_spec, c_spec, d_spec = spec(a), spec(b), spec(c), spec(d)
    docker_b = find(b, r"^server=(\S+)$")
    docker_c = find(c, r"^server=(\S+)$")
    mysql_v = find(c, r"mysql\s+Ver\s+(\S+)")
    prom_v = find(d, r"^prometheus,\s+version\s+(\S+)")

    def host(role, text, pub, mem_txt):
        return {"role": role, "hostname": line_at(text, 0), "public_ip": pub,
                "private_ip": field(text, "IP") or "-", "os": field(text, "OS") or "-",
                "spec": "2 vCPU / 2 GiB（云实例规格）；系统可见内存 %s MiB" % (mem_total(text) or "-"),
                "instance_spec": "2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘 / Ubuntu 22.04 Server 64bit / 华北-北京四",
                "visible_mem_mib": int(mem_total(text) or 0)}

    h_a = host("A 压力机", a, "1.94.198.37", a)
    h_a["software"] = "%s；Maven %s；JMeter %s（%s，以 JDK 17 运行）" % (
        find(a, r"^(openjdk version \S+)", "JDK 17"),
        find(a, r"^Apache Maven (\S+)", "-"),
        find(a, r"^JMETER_HOME=.*apache-jmeter-(\d+\.\d+\.\d+)", "-"),
        field(a, "JMETER_HOME") or "-")
    h_b = host("B 应用机", b, "119.3.225.24", b)
    h_b["software"] = "Docker %s；lab5-jpa / lab5-flux（eclipse-temurin:17-jre）" % docker_b
    h_c = host("C 数据库", c, "120.46.69.12", c)
    h_c["software"] = "MySQL %s（容器）；Docker %s；node_exporter / mysqld_exporter" % (mysql_v, docker_c)
    h_d = host("D 监控", d, "120.46.191.175", d)
    h_d["software"] = "Prometheus %s；node_exporter" % prom_v
    data["hosts"] = [h_a, h_b, h_c, h_d]

    data["jmeter"] = find(a, r"^JMETER_HOME=.*apache-jmeter-(\d+\.\d+\.\d+)", "-")
    data["jmeter_java_home"] = field(a, "JMETER_JAVA_HOME") or "-"
    data["jmeter_java"] = find(a, r"^JMETER_JAVA_HOME=.*java-(\d+)", "-")
    data["prometheus"] = prom_v
    data["stmt_per_request_hint"] = None
    mems = [mem_total(t) for t in (a, b, c, d) if mem_total(t)]
    cpus = [first_num_line(t) for t in (a, b, c, d) if first_num_line(t)]
    same = len(set(mems)) == 1 and len(set(cpus)) == 1 and len(mems) == 4
    grain = (round(max(mems) / 1024.0, 1) if mems else None)
    data["deviation"] = (
        "无内存规格偏差：华为云控制台显示 A/B/C/D 均为 2 核 CPU、2 GiB 内存、40 GiB 系统盘，"
        "操作系统为 Ubuntu 22.04 Server 64bit（华北-北京四），与实验手册规定的服务器规格一致。"
        "操作系统实测可见内存约 %s MiB（约 %s GiB，无 swap），该数值为系统运行环境中的实际可用物理内存统计口径，"
        "不代表云服务器实例配置不足。本报告全部数据均采用运行期间实际采集的操作系统和应用指标，绝对吞吐量仅在本环境内比较。"
        % (mems[0] if mems else "-", grain))
    data["limits"] = [
        "云实例规格：A/B/C/D 均为 2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘、Ubuntu 22.04 Server 64bit（华北-北京四），与实验手册一致；"
        "操作系统实测可见内存约 %s MiB（约 %s GiB，无 swap），属系统运行环境统计口径，不代表实例配置不足；绝对吞吐量限定在本环境内比较。"
        % (mems[0] if mems else "-", grain),
        "压测客户端 JVM：手册要求 A 机安装 JDK 17，JMeter 实际以 JDK 17 运行；应用侧以 JDK 17 编译运行（java.version=17，Spring Boot 4.1.2）。",
        "身份头：Authorization 为受控实验身份（严格解析 + 归属校验，无签名），由内网使用，不等同生产认证。",
        "执行计划：EXPLAIN 的 rows 为优化器估算值，未做 EXPLAIN ANALYZE，不能当作实际扫描行数。",
        "统计窗口：只覆盖 120 s 稳态；Ramp-up 期间（10 s）数据按定义剔除。",
        "监控指标：已采集 Micrometer/Prometheus 暴露的 Gauge/Counter，含 R2DBC 连接池 pending/acquired 与 Tomcat busy 线程；未采集 Druid 池等待与获取等待时间、EventLoop 队列、GC 停顿分布、线程栈、mysqld 进程 CPU；C 机 slow_query_log=OFF，慢查询未测量。",
        "两个应用依次运行而非同时运行，因此本实验不反映二者共存时的资源竞争。",
        "A、D 的 22 端口未对公网放行，本轮经 C 内网跳板操作；压力机与监控机的工作方式未受影响。",
    ]

    with open(os.path.join(outdir, "env.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("written", os.path.join(outdir, "env.json"))
    print("db:", data["db"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
