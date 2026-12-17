# 09_崩溃尝试_10s超时（补充观察，非标准协议）

本目录是 2026-12-16 凌晨追加的一组**派生协议**压测产物：在正式协议（预热 45 s、Ramp-up 10 s、稳态 120 s、响应超时 20 s、JMeter 5.6.3）之外，仅把响应超时收紧为 10 s、取消预热、延长稳态并大幅提高并发，用来回答“能不能把 B 机容器压到崩溃”。

- **不是正式结论数据**：全部轮次 `protocol_standard=false`，未进入 `05_结果数据/` 的正式对比，也不改变报告前 10 章的任何结论；它作为补充观察写入 `01_报告/实验五报告_最终版.docx` 第 11 章。
- **崩溃判定口径**：容器退出（`ExitCode≠0`、`OOMKilled=true` 或 `RestartCount>0`）或 B 机 dmesg 出现新的内核 OOM-kill 记录；仅健康检查失败、请求超时记作“服务级不可用”，不算容器崩溃。
- **结论**：五轮结束后容器均为 `Status=running`、`OOMKilled=false`、`RestartCount=0`、dmesg 无新增 OOM；最强档（Flux，24000 并发、600 s 稳态）错误率 91.13%、健康探活 127/129 失败、JVM 堆峰值 508.5 MiB（上限 512 MiB）、600 s 内 Full GC（G1 Compaction Pause）增加 252 次，但每次仍能回收约 100 MiB，存活集约 250 MiB，未触发 `OutOfMemoryError`，B 机 MemAvailable 最低 273.2 MiB。即“服务级不可用，但容器级未崩溃”。

## 五轮速览（10 s 响应超时派生协议）

| run_id | 服务 / 并发 | ramp + 稳态 | 稳态请求数 | 错误率 | 成功吞吐 (req/s) | 健康探活失败 | 容器结束状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| r20261216_0043 | JPA / 16000 | 30 + 120 s | 359,164 | 51.38%（CONNECT_FAIL） | 1455.34 | 29/35 | running，未 OOM |
| r20261216_0049 | Flux / 400（校准） | 10 + 120 s | 120,226 | 0.00% | 1001.88 | 0/54 | running |
| r20261216_0050 | Flux / 16000 | 30 + 120 s | 141,498 | 79.07% | 246.81 | 30/34 | running，未 OOM |
| r20261216_0054 | Flux / 16000 | 30 + 300 s | 374,334 | 80.07% | 248.67 | 67/70 | running，未 OOM |
| r20261216_0101 | Flux / 24000 | 30 + 600 s | 1,156,306 | 91.13% | 170.90 | 127/129 | running，未 OOM |

汇总表见 `summary_sat_20261216.csv`；完整报告见 `实验五_崩溃尝试报告_20261216.md`。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `实验五_崩溃尝试报告_20261216.md` | 派生协议说明、五轮结果、失效机理、复现命令与收尾状态 |
| `summary_sat_20261216.csv` | 五轮关键指标汇总 |
| `ReadProduct_10s.jmx` | 派生 JMX：仅把 `HTTPSampler.response_timeout` 由 20000 改为 10000，其余同 `03_JMeter/ReadProduct.jmx` |
| `sat/client.py`、`sat/sat_tier.py` | 自建 asyncio 压测客户端与分片驱动（A 机系统可见内存 1771 MiB（2 GiB 实例）下 JMeter 单机只能承载约 4500 活跃线程） |
| `remote/sat/<run_id>/` | 每轮 `*.stat.json`、`*.meta.json`、`*_health.csv`、`*_b_metrics.csv`、`*.crash_evidence.txt`、`*_driver.log`；Flux 高压轮另含 `*.mon.json`（由 `deploy/bench/mon.py` 对 D 机 Prometheus 生成）。为控制包体量，约 270 MB 的分片原始样本 CSV 未入包（留在 A 机 `/root/bench_crash/results/<run_id>/shard*.samples.csv`） |

## 复现方式（A 机）

```bash
# 前置：A 机 /root/bench_crash/ 下有 sat/、product_pairs.csv；B 机仅运行目标容器
python3 sat/sat_tier.py --ver flux --conns 24000 --ramp 30 --total 630 --timeout 10 --shards 4 --run-id r20261216_0101
# JPA 档：--ver jpa --conns 16000 --ramp 30 --total 150 --timeout 10 --shards 4
```

驱动每 2 s 探活 `/actuator/health`（3 s 超时），每 5 s 经 ssh 抓 B 的 `/actuator/prometheus`，结束必抓 `docker ps/inspect`、`free -m`、`dmesg` OOM 与容器日志尾部，`*.meta.json` 记录客户端/驱动/CSV 的 SHA-256 与 `protocol_standard=false`。

## 环境改动与恢复记录

- A 机（压测期间临时放宽，结束后已恢复原值）：`ip_local_port_range 16384–65000`（原 32768–60999）、`tcp_tw_reuse=1`（原 2）、`tcp_max_tw_buckets=65536`（原 5000）、`kernel.threads-max=40000`（原 13234）。
- B 机：测试 Flux 前 `docker stop lab5-jpa && docker start lab5-flux`；结束后已恢复 `lab5-flux` 停止、`lab5-jpa` 运行（8081 健康检查 200）。
- D 机：曾尝试作为第二台 JMeter 压力机，因 JMeter 内存抖动导致整机失联后放弃；临时部署的 JDK 17 / JMeter / 密钥 / 脚本已全部清理，Prometheus :19090 正常，仅保留监控角色。
- 压测期间 B 机容器日志出现大量 `UnsupportedOperationException ... ServerHttpResponse already committed (200 OK)` 与 Netty 解码相关栈，压测停止后服务恢复，容器未重启。
