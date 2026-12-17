# 最后一轮 Linux/Ubuntu 真实校验证据

> **历史版本说明（2026-12-17 环境信息纠错后补注）**：本文为当时的审计/校验记录，原文保留不改写。文中关于“手册要求 4 GB、实测 1771 MiB 未达手册要求 / DEVIATION”的判断已作废——华为云控制台确认四台均为 2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘（Ubuntu 22.04 Server 64bit，华北-北京四），与实验手册规定的服务器规格一致，1771 MiB 为操作系统可见内存统计口径；A 机公网 IP 原记录 1.94.196.37 系采集脚本固定值，已按控制台更正为 1.94.198.37（内网 172.31.6.101 未变）。当前环境结论以 `00_环境证据/环境核对说明_20261217.md`、`06_文档/03_环境差异清单.md` 与 `最终修改记录.md` 第七节为准。

所有命令均在老师指定的 C 机（`hcss-ecs-e373`，Ubuntu 22.04.5 LTS，GNU coreutils 8.32）上实际执行，非本地 Windows 模拟。

## 一、SHA-256 清单校验

上传方式：把 `SHA256SUMS.txt` 覆盖的全部文件按 POSIX 路径打成 tar.gz，经 SSH exec 通道分块 base64 传到 C 机 `/root/sha_check/`，解包后执行：

```bash
cd /root/sha_check
sha256sum -c SHA256SUMS.txt > sha_check.out 2>&1
echo RC=$?
echo OK=$(grep -c ': OK$' sha_check.out) FAIL=$(grep -cv ': OK$' sha_check.out)
head -5 sha_check.out; echo '--- tail ---'; tail -5 sha_check.out
```

`SHA256SUMS.txt` 在全部最终文件（含本报告与 `实验五最后一轮整改验收报告.md`）稳定后**最后生成**，全部路径为 POSIX `/`、无反斜杠、无 `..`、无重复、不含自身；本地 `final_gate.py` 门禁 22 逐行严格解析并校验全部条目。最终一次 Ubuntu 实测的完整命令与输出保存在包外工作区 `work/Linux_SHA256_最终校验输出.txt`，远端输出保存在 `/root/sha_check/sha_check.out`；结果为 `RC=0`、`FAIL=0`，OK 数等于清单条目数（见上述工作区日志中的 `OK=` 行）。

历史记录（供追溯，非最终口径）：早期 299 项与 301 项清单在 C 机分别得到 `OK=299 FAIL=0`、`OK=301 FAIL=0`；vFinal 合并版收尾后清单重新生成，以上述工作区日志为准。

## 二、数据库恢复脚本实测（隔离容器，不触碰生产库）

在 C 机创建隔离容器 `lab5-mysql-verify`，实际执行修复后的 `/root/verify/06-import-db.sh` 两次：

- 第一次：从 `oomall_demo.sql.gz` 导入，`ANALYZE TABLE`、行数/索引/外键/字段门禁全部 OK，输出 `/root/verify/db-evidence.txt`（3,141 bytes）。
- 第二次：先备份再 DROP，备份落宿主机 `/root/verify/backups/backup-oomall_demo-20261213224011.sql.gz`，353,814 bytes，SHA-256 `0271cdae5e965760f64c83fda3bb61749f75487c53534aa6fc4ea27d0252c526`，`gzip -t` PASS。
- 证据 `/root/verify/backup.json`：`host_path: true`、`gzip_test: PASS`、`mysqldump_args: --single-transaction --routines --triggers --databases oomall_demo`。
- root 认证使用容器内权限 600 的 `/root/.lab5-my.cnf` + `--defaults-extra-file`，命令行不出现明文口令。
- 生产容器 `lab5-mysql` 与 `mysqld-exporter` 保持运行，未被停止或重建。

## 三、脚本语法、编译与模拟测试

```bash
bash -n deploy/01-setup-A.sh deploy/02-setup-B.sh deploy/03-setup-C.sh deploy/04-setup-D.sh \
         deploy/05-deploy-B.sh deploy/06-import-db.sh deploy/bench/*.sh deploy/tools/tests/*.sh
python3 -m py_compile deploy/tools/*.py deploy/bench/*.py deploy/tools/tests/*.py
python3 deploy/tools/tests/test_verify_all_sim.py .    # 15/15
python3 deploy/tools/tests/test_stat_protocol.py .     # 11/11
python3 deploy/tools/tests/test_mon_sim.py .           # 15/15
bash deploy/tools/tests/run_join_sim.sh . && python3 deploy/tools/tests/test_join_scripts_sim.py .  # 11/11
```

C 机 Python 3.10.12 编译通过。报告 DOCX 由带 `python-docx` 的本地环境生成，PDF 由 Word 后期绑定导出；最终门禁在具备 `python-docx` 与 `pypdf` 的环境执行，门禁 25 已实际提取并扫描 PDF 正文（不再标 NOT_RUN）。

## 四、说明边界

- `04-setup-D.sh` 已在脚本内加入 Docker 安装并通过 `bash -n`，但**未在 D 机从干净 Ubuntu 清空重装**，该项为 NOT_RUN。
- `verify_all.py` 已完成 15 场景模拟测试（含四状态），但**未在 B 机真实切换四状态**做全量实测，该项为 NOT_RUN。
- `03-setup-C.sh` 未在生产 C 机完整从零执行，仅用隔离容器验证 `06-import-db.sh`，该项为 NOT_RUN。
- 4 GB 内存为 DEVIATION，两个远程 Git 地址为 BLOCKED；均不写成 PASS。
