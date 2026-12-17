# 审计提取证据说明（2026-12-17）

本目录保存 2026-12-17 只读审计阶段从**既有原始数据**与 D 机 Prometheus 历史中提取的机器可读结果，用于支撑最终整改报告新增的 5.3、6.1、6.2、6.3 节、第 11 章修订以及 `06_文档/` 下的分析文档；同日晚些时候（repeat02 / repeat03 两轮正式协议重复完成后）又追加了新两轮 20 窗的同口径提取、独立复算与 meta 回填记录，用于支撑报告第 12 章（表16–表21）与三轮汇总（见 `05_结果数据/三轮正式实验汇总/`）。

- **来源**：D 机 Prometheus（`prom/prometheus:v2.54.1`，数据目录 `/prometheus`，保留 15 天，经 D 机 SSH 端口转发只读查询），查询区间严格取各档 `meta.json` 的 `[window_start_ms, window_end_ms)`，步长 1 s；以及 `03_JMeter/product_pairs.csv`、`04_数据库/product.sql`、`05_结果数据/` 内既有 stat/meta/JTL 文件。
- **性质**：只读提取与派生计算；未修改业务代码、数据库、JMX/CSV、服务器配置；未重跑压力或崩溃测试；未连接 A 机。
- **校验**：提取值与 `05_结果数据/监控复采_v4.tgz` 的 15 份 `mon_v4` 逐项比对——`app_cpu_frac` 均值最大差 4.7e-7、`db_global_questions` 增量差 0、B/C 机 CPU 差 ≤4.7e-5 个百分点；5 轮高负载 stat 与 `09_崩溃尝试_10s超时/summary_sat_20261216.csv` 全部一致。

| 文件 | 内容 | 支撑文档 |
|---|---|---|
| `prom_15_windows.json` / `.csv` | 正式主实验 + Join 补充实验 15 个窗口、65 项指标（应用、主机、MySQL）的窗口统计（Gauge 均值/最大，Counter 端点增量） | `MySQL内部状态分析.md`、`单位请求CPU成本分析.md`、报告 6.1/6.2/6.3 节与表 9–11 |
| `mysql_extra.json` | 15 窗补充 MySQL 指标（缓冲池页与字节、`threads_created`、`connections`、`aborted_*`、行锁/表锁、`cmd_*`、`max_used_connections`）及空闲背景窗口（`idle_120s`，2026-12-17 11:29–11:31） | `MySQL内部状态分析.md` |
| `derived_metrics.json` | 15 行：业务统计（stat）、应用资源（app，含 `cpu_ms_per_request` 派生值）、主机 CPU/内存（host）、MySQL 统计（mysql）及与 `mon_v4` 的核对字段 | `单位请求CPU成本分析.md`、`MySQL内部状态分析.md`、报告表 8/10/11 |
| `pairs_analysis.json` | 800 组测试数据的行数、唯一 ID、范围、店铺分布、关联数分布、在售统计、样本与全表对照、top15 关联商品 | `800组商品数据分析.md`、报告 5.3 节与表 6 |
| `pairs_db_crosscheck.json` | 800 个商品 ID 与 C 机数据库逐条交叉核对（`shop_id` 一致性、有效在售条数） | `800组商品数据分析.md` |
| `product_pairs_summary.json` | `03_JMeter/product_pairs.csv` 的 SHA-256、行数摘要 | `800组商品数据分析.md` |
| `repeatability.json` | 三批次（1710/1932/2047）的协议条件（meta 字段、日志 JDK 版本、containers.log 片段）与相对 2047 的偏差 | `实验重复性分析.md`、报告 9.1 节 |
| `crash_audit.json` | 5 轮高负载（20261216_0043/0049/0050/0054/0101）stat 与 summary CSV 逐项核对（样本数、错误率、吞吐、健康探活） | `高负载测试分析.md`、报告第 11 章 |
| `prom_crash_windows.json` | 5 轮高负载窗口的 A/B/C/MySQL 主机指标、Prometheus 可用性与中断区间（`A_availability`）、0043 轮整窗缺失记录 | `高负载测试分析.md`、报告表 15 |
| `prom_repeat_windows.json` / `.csv` | 新两轮 repeat02、repeat03 共 20 个窗口、同 65 项指标的窗口统计（与 `prom_15_windows.json` 同口径） | `MySQL内部状态分析.md` 1.1 节、`单位请求CPU成本分析.md` 2.2 节、`三轮正式实验结果分析.md`、报告表20/表21 |
| `mysql_extra_repeat.json` | 新两轮 20 窗的 MySQL 补充指标（缓冲池页与字节、`threads_created`、`connections`、`aborted_*`、行锁/表锁、`cmd_*`、`max_used_connections`）；2047 15 窗的对应值见 `mysql_extra.json`（缓冲池空闲页/其它页在两批分别为 6315/40 与 6311/44，数据页均为 1837） | `MySQL内部状态分析.md` 1.1 节、报告表21 |
| `recompute_check_repeat.json` | 新两轮 20 档独立复算：JTL/日志哈希与 meta 一致、`jmeter_exit_code=0`、窗口 120000 ms、`Running test (epoch_ms)` +10 s / +130 s、stat 窗口与分母、mon 窗口与缺失项；20/20 一致 | `实验重复性分析.md`、`三轮正式实验结果分析.md`、报告 12.1 |
| `meta_mode_backfill_repeat.json` | 新两轮 20 份 `meta.json` 归档后追加识别字段（`mode/target_container/prometheus_job/protocol_standard/nonstandard`，规则同 2047，只追加不改测量值，幂等）的前后 SHA-256 | `实验重复性分析.md`、`三轮正式实验结果分析.md` |

**未包含**：D 机 Prometheus 的 1 s 步长原始序列（原始提取脚本与 raw 序列保留在工作区审计目录，未纳入提交包）；`06_文档/00_只读审计报告_20261217.md` 为本次提取的方法与完整审计说明。
**未验证边界**：上述文件中的 `NOT_AVAILABLE` / `NOT_MEASURABLE` 项（慢查询、Druid 池等待、EventLoop 队列、GC 分布、mysqld 进程 CPU、0043 整窗监控、客户端进程 CPU/RSS、A 机 fd 上限等）均未补测。新两轮 20 窗的 `db_buffer_pool_pages_free` / `db_buffer_pool_pages_data` 在 65 项模板中为 `no_data`（与 2047 相同），实际缓冲池页由 `mysql_extra_repeat.json` 的 `bp_pages_data/free/misc` 与 `bp_bytes_data` 取到（数据页 1837、空闲页 6311、其它页 44、`bytes_data` 30,097,408 B ≈ 28.7 MiB）。
