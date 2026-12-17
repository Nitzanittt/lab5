#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""实验五运维小工具：通过 C 跳板访问 A/D，直连 B/C。

安全约定（整改项）：
  * 本文件**不含任何默认口令**；凭据只能来自环境变量或权限 600 的凭据文件
  * 必须校验主机指纹（known_hosts + RejectPolicy），禁止自动添加未知主机密钥、禁止关闭主机指纹校验
  * 优先使用密钥登录（LAB5_KEY），口令登录仅作为备用

用法：
  export LAB5_USER=root
  export LAB5_PWD_FILE=~/.lab5/cred          # 或 export LAB5_PWD=...
  export LAB5_KNOWN_HOSTS=~/.ssh/lab5_known_hosts
  python ops.py A "hostname"                 # 在 A 上执行命令（经 C 跳板）
  python ops.py all "date"
  python ops.py put A 本地文件 /root/远端文件
  python ops.py get A /root/远端文件 本地路径
  python ops.py scan > ~/.ssh/lab5_known_hosts   # 只输出指纹，需人工核对后再信任

退出码：0 成功；非 0 失败（不吞异常）。
"""
import os
import stat
import subprocess
import sys

import paramiko

C_HOST = "120.46.69.12"
HOSTS = {"A": "172.31.6.101", "B": "119.3.225.24", "C": "120.46.69.12", "D": "172.31.6.72"}
JUMP_VIA = {"A": C_HOST, "D": C_HOST}          # B、C 公网直连
USER = os.environ.get("LAB5_USER", "root")
KNOWN_HOSTS = os.path.expanduser(os.environ.get("LAB5_KNOWN_HOSTS", "~/.ssh/lab5_known_hosts"))


def load_secret():
    """口令只从环境变量或 600 权限文件读取，缺一即报错。"""
    if os.environ.get("LAB5_PWD"):
        return os.environ["LAB5_PWD"]
    path = os.path.expanduser(os.environ.get("LAB5_PWD_FILE", "~/.lab5/cred"))
    if os.path.isfile(path):
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & 0o077:
            sys.exit("凭据文件权限过宽（%o），请 chmod 600 %s" % (mode, path))
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return None


def _connect(ip, sock=None, pwd=None):
    c = paramiko.SSHClient()
    # 只信任 known_hosts 中已存在的指纹；缺失即失败（不做自动信任）
    c.load_host_keys(KNOWN_HOSTS)
    c.set_missing_host_key_policy(paramiko.RejectPolicy())
    key = os.path.expanduser(os.environ.get("LAB5_KEY", "")) if os.environ.get("LAB5_KEY") else None
    c.connect(ip, 22, username=USER, password=None if key else pwd, sock=sock,
              key_filename=key, timeout=25, banner_timeout=30, auth_timeout=30,
              look_for_keys=bool(key), allow_agent=bool(key))
    return c


def client(name):
    pwd = load_secret()
    if not pwd and not os.environ.get("LAB5_KEY"):
        sys.exit("缺少凭据：请设置 LAB5_PWD / LAB5_PWD_FILE（600）/ LAB5_KEY 之一")
    ip = HOSTS.get(name, name)
    jumper = JUMP_VIA.get(name)
    if not jumper:
        return _connect(ip, pwd=pwd), None
    j = _connect(jumper, pwd=pwd)
    ch = j.get_transport().open_channel("direct-tcpip", (ip, 22), ("127.0.0.1", 0), timeout=20)
    return _connect(ip, sock=ch, pwd=pwd), j


def run(name, cmd, timeout=900):
    c, j = client(name)
    try:
        _, out, err = c.exec_command(cmd, timeout=timeout, get_pty=False)
        o = out.read().decode("utf-8", "replace")
        e = err.read().decode("utf-8", "replace")
        rc = out.channel.recv_exit_status()
    finally:
        c.close()
        if j:
            j.close()
    return rc, o, e


def put(name, local, remote):
    c, j = client(name)
    try:
        s = c.open_sftp()
        s.put(os.path.abspath(local), remote)
        s.close()
    finally:
        c.close()
        if j:
            j.close()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    mode = sys.argv[1]
    if mode == "scan":
        # 仅打印指纹，供人工核对；不写入 known_hosts
        for n, ip in HOSTS.items():
            p = subprocess.run(["ssh-keyscan", "-t", "ed25519,rsa", ip],
                               capture_output=True, text=True)
            sys.stdout.write(p.stdout)
        return 0
    if mode == "put":
        put(sys.argv[2], sys.argv[3], sys.argv[4])
        print("put ok:", sys.argv[2], "->", sys.argv[4])
        return 0
    if mode == "get":
        c, j = client(sys.argv[2])
        try:
            s = c.open_sftp(); s.get(sys.argv[3], sys.argv[4]); s.close()
        finally:
            c.close()
            if j:
                j.close()
        print("get ok")
        return 0
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    targets = list(HOSTS) if mode == "all" else [mode]
    cmd = sys.argv[-1]
    rc_all = 0
    for t in targets:
        try:
            rc, o, e = run(t, cmd)
        except Exception as ex:
            print("=== %s (%s) FAIL %s: %s" % (t, HOSTS.get(t, "?"), type(ex).__name__, ex))
            rc_all = 9
            continue
        print("=== %s (%s) rc=%d" % (t, HOSTS.get(t, "?"), rc))
        if o.strip():
            print(o.rstrip())
        if e.strip():
            print("[stderr] " + e.rstrip()[:800])
        if rc != 0:
            rc_all = rc
    return rc_all


if __name__ == "__main__":
    sys.exit(main())
