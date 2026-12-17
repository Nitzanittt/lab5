# 异常与中止记录（2026-12-17 新增重复实验执行过程）

本目录保存 2026-12-17 执行 repeat02 / repeat03 两轮正式协议重复实验期间**被中止、未纳入统计**的全部尝试的原始文件。所有尝试均为 **INCOMPLETE**：不进入三轮汇总、不进入任何报告表格、不改变任何结论。

## 1. 目录与状态

| 目录 | 尝试内容 | 状态 | 中止原因 | 保留的原始文件 |
|---|---|---|---|---|
| `aborted_20261217_repeat02_warmup60/` | repeat02 第一次误启动 | INVALID（协议偏差，未进入测量） | 驱动脚本未传 `WARMUP`，使用脚本默认值 60 s（正式协议 45 s）。发现后立即终止，未进入 measured 阶段 | `driver.log`（首行 `warmup=60s`）、`jpa_1_jmeter.log`、`jpa_1.jtl`、`nohup.log` |
| `INCOMPLETE_20261217_repeat02_attempt1/` | repeat02 第二次尝试（预热 45 s） | INCOMPLETE（完成 jpa/1、jpa/10，缺 jpa/50–200 与 flux 五档） | 16:17:20 完成 jpa/10 后，jpa/50 启动前 A 机（172.31.6.101）到 B 机的 SSH 管理连接被 B 机 sshd MaxStartups 限流重置（`kex_exchange_identification: read: Connection reset by peer`），驱动按设计中止 | `driver.log`、`driver.log.keep`、jpa/1 与 jpa/10 的 jtl/meta/mon/stat、JMeter 日志（JTL 与日志打包为 tgz） |
| `INCOMPLETE_20261217_repeat02_attempt2_reused_jvm/` | repeat02 第三次启动（预热 45 s） | INCOMPLETE（协议一致性主动中止，未进入统计） | 启动后发现 jpa/1 复用了 attempt1 遗留的 `lab5-jpa` 容器（`container_started_for_this_tier=0`），与 2047 首档“新启动容器”不一致；在 jpa/1 进入 measured 数秒后中止，停止容器后重新执行 | `driver.log`、`jpa_1.jtl`、`jpa_1_jmeter.log` |
| `INCOMPLETE_20261217_repeat03_attempt1_abort_at_flux1/` | repeat03 第一次尝试（预热 45 s） | INCOMPLETE（完成 JPA 五档，缺 WebFlux 五档） | 17:11:26 完成 jpa/200 后，flux/1 启动前 A→B 的 SSH 管理连接被 B 机 sshd MaxStartups 限流重置（同一时段 B 机公网 22 端口有多个外部 IP 的 SSH 尝试），驱动中止 | `driver.log`、JPA 五档 jtl/meta/mon/stat、JMeter 日志（JTL 与日志打包为 tgz） |
| `证据/B机auth.log_sshd限流摘录_20261217.txt` | B 机 `/var/log/auth.log` 中与 MaxStartups 限流及 172.31.6.101 连接相关的摘录（60 行） | 证据 | 显示 16:17:21（1 分 08 秒、丢 4 连接，含 172.31.6.101）与 17:11:26（24 秒、丢 1 连接，即 172.31.6.101:40494）两次限流事件，以及 16:28:41、17:05:57 两次仅丢弃外部 IP 的限流事件 | — |

## 2. 最终纳入统计的有效轮次

| 轮次 | run_id | 完成情况 | 纳入统计 |
|---|---|---|---|
| 第 1 轮 | `r20261213_2047` | 2026-12-13 完成，10 档，原始文件未改动（A 机目录 54 个文件 SHA-256 前后一致） | 是 |
| 第 2 轮 | `r20261217_repeat02` | 2026-12-17 16:21:53–16:52:36 在干净容器状态下完整完成 10 档（jpa/1 与 flux/1 均为新启动容器） | 是 |
| 第 3 轮 | `r20261217_repeat03` | 2026-12-17 17:11:59–17:42:42 在干净容器状态下完整完成 10 档（jpa/1 与 flux/1 均为新启动容器） | 是 |

被中止的尝试均**保留原始数据、未删除失败样本、未计入任何统计**；重跑使用相同 run_id、相同协议（45 s 预热、130 s 总时长、Ramp-up 10 s、稳态 120 s、JMX/CSV/JAR 不变、顺序 JPA→WebFlux、同版本五档复用同一 JVM），未修改 B 机 sshd 配置或安全组。

## 3. 失败原因说明

B 机（119.3.225.24）公网 22 端口长期存在大量外部 SSH 暴力尝试（2026-12-17 当日 auth.log 中 Invalid user / Failed password 等记录约 3.9 万条）。这些 preauth 连接占用 sshd 的 MaxStartups 配额（`maxstartups 10:30:100`），使 A 机（172.31.6.101）用于切换容器与健康检查的合法管理连接在个别时刻被随机丢弃。该问题属于 B 机公网管理入口的外部干扰，与 B 机应用容器、MySQL、压测客户端负载均无关：被中止时 B 机容器无重启、无 OOM，A 机无残留进程，D 机 Prometheus 正常。受约束限制，本轮未修改 B 机 sshd 配置或安全组，而是在保留证据后按原协议重试，直至两轮各 10 档完整完成。
