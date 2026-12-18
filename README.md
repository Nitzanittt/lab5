# 实验五 最终提交材料

课程：JavaEE 平台技术（厦门大学软件工程 2024 级）
题目：同等业务查询语义下 WebFlux+R2DBC 与 Spring MVC+JPA 商品查询性能对比实验
最终报告：`01_报告/实验五报告_最终版.docx` 与 `01_报告/实验五报告_最终版.pdf`
实验报告（最终版）：`01_报告/实验五报告.pdf`（11 页，含中英文摘要与关键词、实验分析、15 张复核图、2.4.4 高负载与崩溃测试、手册要求完成情况表与参考文献；与最终报告同批三轮正式数据，不改动最终报告的统计结论）

本包为**最终整改 + 两轮重复实验**后的完整提交。正式结论数据来自老师指定的 A/B/C/D 四台服务器上、按同一正式协议完成的三轮独立重复：**第 1 轮 `r20261213_2047`（2026-12-13）、第 2 轮 `r20261217_repeat02`、第 3 轮 `r20261217_repeat03`（2026-12-17）**，每轮 10 档、共 30 个有效窗口；Join 补充 `r_join_2047` 单独统计、不计入三轮。更早的旧机器数据、旧报告与整改前口径留档在 `07_整改前历史/`，**不是本次结论依据**。

另：2026-12-16 追加了一组 **10 s 响应超时派生协议的崩溃尝试**（`09_崩溃尝试_10s超时/`），属于**非标准协议**的补充观察（`protocol_standard=false`），只用于考察承载边界与失效模式，**不进入正式结论、不改动前文任何正式数据**；相应内容已写入 `01_报告/实验五报告_最终版.docx`（第 11 章）与同名 PDF。2026-12-17 执行 repeat02 / repeat03 期间的 4 次中止/无效尝试（INVALID / INCOMPLETE）原始证据保存在 `05_结果数据/异常与中止记录/`，未纳入任何统计。

> **2026-12-17 环境信息纠错**：按华为云控制台截图与实验手册核对——四台云实例规格为 2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘（Ubuntu 22.04 Server 64bit，华北-北京四），与手册一致，原"4 GB 内存 DEVIATION"判断作废；OS 实测可见内存 1771 MiB 作为统计口径保留；A 机公网 IP 由环境采集脚本固定写入的 1.94.196.37 更正为控制台确认的 1.94.198.37（内网 172.31.6.101 未变，实验期间仅用内网访问）；JMeter 实际运行 JDK 17.0.21.1（非系统默认的 JDK 21.0.13.1）。详见 `00_环境证据/环境核对说明_20261217.md`。

> 请务必区分：**当前正式结果** 三轮 `r20261213_2047` / `r20261217_repeat02` / `r20261217_repeat03`（第 1 轮复算见 `05_结果数据/recompute_check_final.json`，新两轮复算见 `05_结果数据/审计提取证据_20261217/recompute_check_repeat.json`，20/20 一致）与**历史复算批次** `r20261213_1710` / `r_join_1719`（`05_结果数据/recompute_check_archive_1710_1719.json`，仅留档）；1710 与 1932 因协议不同/不完整不能算同协议重复。

## 一、统一事实（全包一致）

| 项 | 值 |
| --- | --- |
| 正式报告 | `01_报告/实验五报告_最终版.docx` / `.pdf` |
| JMeter | 5.6.3，`/opt/apache-jmeter-5.6.3/bin/jmeter`（`JMETER_HOME=/opt/apache-jmeter-5.6.3`） |
| Maven | 3.6.3 |
| Java | 两工程 `java.version=17`、Spring Boot 4.1.2；构建 / JMeter / 运行容器均为 JDK 17（A 机系统默认 JDK 21.0.13.1 仅影响未显式指定 `JAVA_HOME` 的命令；JMeter 由 `JAVA_HOME` 显式指定以 JDK 17.0.21.1 运行，不是 JDK 21） |
| Prometheus | v2.54.1，端口 19090，`scrape_interval=1s`、`evaluation_interval=1s`，7 个 target |
| 压测口径 | 总时长 130 s、Ramp-up 10 s、稳态窗口 120 s、预热默认 45 s |
| 统计窗口 | `[window_start_ms, window_end_ms)` 左闭右开，`throughput = samples_in_window / 120` |
| 百分位 | nearest-rank `ceil(p*n/100)-1` |
| 当前正式批次复算 | 第 1 轮：`deploy/bench/recompute_final.py` → `05_结果数据/recompute_check_final.json`（15 份，0 份不一致）；第 2、3 轮：`recompute_check_repeat.json`（20 份，20/20 一致） |
| 三轮重复 | 每轮 JPA 1→10→50→100→200、WebFlux 1→10→50→100→200，各 10 窗；共 30 窗；每架构每并发 3 次有效测量；吞吐 CV 0.34%–1.72%；错误率 0；n=3 仅描述性统计、不宣称统计显著性 |
| 云实例规格 | 华为云控制台：四台均为 2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘、Ubuntu 22.04 Server 64bit（华北-北京四），与实验手册一致；OS 实测可见内存约 1771 MiB（约 1.7 GiB，无 swap）属系统统计口径，不代表实例配置不足（2026-12-17 核对） |
| Git 远程 | JPA / WebFlux 只有本地仓库，远程 origin 待授权 → **BLOCKED** |

## 二、目录说明

| 目录 | 内容 |
| --- | --- |
| `00_环境证据/` | 四台实机 `lab5-env-A/B/C/D.txt`、`env.json`（2026-12-17 纠错后）、`env_原始采集_20261213.json`（原始记录另存）、`环境核对说明_20261217.md`、`prometheus.yml`（D 机真实配置） |
| `01_报告/` | 最终报告 DOCX + PDF，`图/`（PNG 原图）；旧报告移入 `07_整改前历史/`，未删除 |
| `02_源码/` | `jpa/`、`webflux/`、`clonefactory/` 三个工程，各有本地 Git 仓库（`main` 分支，无 remote origin） |
| `03_JMeter/` | `ReadProduct.jmx`、`product_pairs.csv`（`shop_id,id` 表头 + 800 行） |
| `04_数据库/` | `product.sql`（实验三原始数据来源）、`product.sql.sha256`、`oomall_demo.sql.gz`（实际导入的可复现转储，两个哈希分别留存） |
| `05_结果数据/` | `summary.csv/md`、`recompute_check_final.json`（第 1 轮 15 份独立复算）、`recompute_check_archive_1710_1719.json`（历史批次）、`percentile_algorithm_check.json`、`mon_counter_boundary_check.json`、`batch_compare.json`、`contract.json`、`ab.json`、`rtt.json`；`正式批原始JTL.tgz`（第 1 轮 15 份 JTL）、`jmeter_logs.tgz` + `正式批JMeter日志/`、`监控复采_v4.tgz` + `mon_v4/`、`主实验/r20261213_2047/`、`主实验/r20261217_repeat02/`、`主实验/r20261217_repeat03/`、`Join补充实验/r_join_2047/`、`SQL证据/`、`recomputed/`、`r20261213_1932/`、`三轮正式实验汇总/`（all_runs、throughput/latency/error/comparison、resource_summary、repeatability_summary.json、repeatability_report.md）、`异常与中止记录/`（4 次中止/无效尝试与 B 机 auth.log 限流摘录）、`审计提取证据_20261217/`（含新两轮 `prom_repeat_windows.*`、`mysql_extra_repeat.json`、`recompute_check_repeat.json`、`meta_mode_backfill_repeat.json`） |
| `06_文档/` | `02_整改完成情况.md`、`03_环境差异清单.md`、`04_SQL证据.md`、`07_波动与协议修订.md`、`最后一轮整改前审计.md`，以及 2026-12-17 只读审计与三轮重复后新增/更新的 `800组商品数据分析.md`、`MySQL内部状态分析.md`、`单位请求CPU成本分析.md`、`实验重复性分析.md`、`高负载测试分析.md`、`实验五答辩问题与证据.md`、`实验五补充答辩问题与证据.md`、`三轮正式实验结果分析.md`、`三轮实验波动与稳定性分析.md` |
| `deploy/` | 可复现脚本：`01~04-setup-*.sh`、`05-deploy-B.sh`、`06-import-db.sh`、`build-all.sh`、`bench/`（压测/统计/监控/契约/复算/A-B 对照）、`tools/`（自检、SSH、汇总、出图、报告、门禁） |
| `07_整改前历史/` | 旧口径报告与作废数据留档，不删除、不覆盖 |
| `prometheus/`、`00_环境证据/prometheus.yml` | D 机实际配置原文 |
| `.env.example` | 只含变量名与占位符；真实 `.env`、私钥、口令文件不入库 |
| `SHA256SUMS.txt` | 交付文件哈希清单（POSIX `/`，在 Ubuntu 上 `sha256sum -c` 通过） |
| `实验五最终整改验收报告.md`、`最终验收对照.md`、`实验五三轮重复实验验收报告.md` | 整改交代、手册要求逐项对照与三轮重复执行/验收记录 |
| `最终修改记录.md`、`最终证据清单.md` | 2026-12-17 最后一轮整改的逐项修改记录与证据索引 |
| `08_部署与运行手册.md` | 从零跑通全流程的 10 步顺序、坑与验收状态 |
| `09_崩溃尝试_10s超时/` | 非标准协议补充观察：10 s 响应超时派生协议的五轮崩溃尝试（`sat/` 压测客户端、`ReadProduct_10s.jmx`、报告、汇总 CSV、`remote/sat/<run_id>/` 各轮 stat/meta/health/b_metrics/evidence/mon）；不进入正式结论 |

## 三、复现路径（详见 `08_部署与运行手册.md`）

0. 凭据：`cp .env.example .env && chmod 600 .env`，填真实值；SSH 用 `LAB5_KNOWN_HOSTS` + `RejectPolicy`，A/D 经 C 内网跳板。变量统一 `MYSQL_ROOT_PASS` / `DB_PASSWORD` / `MYSQLD_EXPORTER_USER` / `MYSQLD_EXPORTER_PASSWORD`（无 `DB_PASS` / `EXPORTER_USER`）。
1. A/B/C/D 环境安装：`01-setup-A.sh`（JDK 17 / Maven 3.6.3 / JMeter 5.6.3 保留原版本目录）、`02-setup-B.sh`、`03-setup-C.sh`（先备份再替换）、`04-setup-D.sh`（脚本内自行安装 Docker）。
2. C 数据库备份、导入、门禁：`06-import-db.sh` 用容器内 600 权限 option file 认证，备份落宿主机 `/root/lab5-backups/` 并校验 SHA-256 后才 DROP，`ANALYZE TABLE`，逐项校验行数/索引/外键/字段。
3. A 构建：`bash deploy/build-all.sh`（JDK 17、Spring Boot 4.1.2，**不带** `-DskipTests`）。
4. B 部署：`05-deploy-B.sh` **只创建容器不启动**；`bench/run_one.sh` 每档断言只运行一个应用，同一版本 5 档复用同一 JVM。
5. D 监控配置：Prometheus v2.54.1:19090、scrape 1 s、7 target；4 台 node + MySQL 必须 UP，未运行应用 target DOWN 属预期。
6. 单版本启动 → health → 预热 45 s → 正式压测 → 停止/切换：`WARMUP=45 bash deploy/bench/driver.sh <run_id>`；Join 用 `driver_join.sh`。
7. 数据生成：`bench/stat.py`（120 s 窗口 + nearest-rank）、`bench/mon.py`（Gauge `[start,end)`；Counter 端点法记录实际覆盖秒数）、`meta.json` 记录窗口与各类 SHA-256、`contract.py` 14 例。
8. 当前正式批次复算：`python deploy/bench/recompute_final.py .`（直接读 `正式批原始JTL.tgz`，核对 JTL / meta / JMeter 日志哈希与 `Running test (epoch_ms)`）。
9. 汇总和报告：`tools/agg.py` → `tools/charts.py` → `tools/build_report.py` → PDF。
10. 最终门禁和打包：`bash -n` / `py_compile` / `sha256sum -c SHA256SUMS.txt` / `python3 deploy/tools/final_gate.py`。

## 四、关键结论（三轮正式重复：2047 / repeat02 / repeat03，共 30 个有效窗口）

1. 五档并发（1/10/50/100/200）下三轮吞吐均值：JPA **404.99 / 1501.95 / 1620.16 / 1608.96 / 1588.75 req/s**，WebFlux **388.31 / 1266.42 / 1309.70 / 1299.94 / 1294.74 req/s**；JPA 在全部 5 档、全部 3 轮（15/15 次同档配对）吞吐更高，均值领先 **+4.30% 至 +23.77%**；各档吞吐 CV 0.34%–1.72%。
2. 高并发下 WebFlux 尾延迟更低且三轮一致：P99 中位数 50/100/200 并发为 WebFlux 63 / 103 / 182 ms 对 JPA 80 / 243 / 715 ms；10 并发 JPA 更低（15 对 18 ms）；1 并发相同（4 ms）。平均延迟则是 JPA 在全部档位、全部轮次更低（200 并发 125.81 对 154.43 ms）。
3. 三轮 30 窗合计 4,422,212 条请求、0 条错误；饱和档 B 机 CPU 三轮 97.0%–99.4%；JPA 200 并发 Tomcat busy 均值 178.4/最大 200，WebFlux 50/100/200 并发 R2DBC pending 均值 19.0 / 69.0 / 168.9。
4. 两版本 6 个用例下**业务 SELECT 条数逐项相同**（4/4/1/1/4/3），状态码与 errno 逐项相同；但 SQL 文本不同、事务控制语句数不同（JPA/Druid 5 条、WebFlux/r2dbc-pool 2 条），因此只说"查询条数与语义对应一致"，不说 SQL 逐字相同。契约 14/14 PASS，两版本响应体逐字节一致。
5. 补充实验：同一 JPA 工程切换为关联映射实现后，同档吞吐提升 **+24.2% 至 +28.3%**；该实验为单轮、仅 JPA、Com_select 约 3.00（无该模式 general_log），不参与三轮统计与两版本正式对比结论。高负载 5 轮为非标准派生协议，同样不计入三轮。
6. **三轮数据逐项独立复算一致**：第 1 轮 15 份（含 Join）见 `recompute_check_final.json`；第 2、3 轮 20 份见 `recompute_check_repeat.json`（20/20 一致）；每轮 meta 记录 JMX/CSV/JTL/日志哈希，三轮 JMX/CSV/JAR 哈希一致、稳态窗口均 120 s、监控缺失均 0。旧口径把 130 s 当分母，相对正确吞吐量低估约 7.7%；正确口径的结果比旧口径高约 8.3%。
7. **统计边界**：n=3 只提高稳定性证据，只报告均值、样本标准差、极差、CV、中位数与范围，不做统计显著性检验、不给 p 值或置信区间；不写成"已证明所有环境下 JPA 必然比 WebFlux 快"。

## 五、必须一并看的环境说明、局限与阻塞项

1. **服务器规格与实验手册一致**：华为云控制台显示四台均为 **2 核 CPU / 2 GiB 内存 / 40 GiB 系统盘、Ubuntu 22.04 Server 64bit、华北-北京四**，与手册要求一致，**不存在内存规格不达标问题**（2026-12-17 按控制台截图纠正，详见 `00_环境证据/环境核对说明_20261217.md`）。操作系统实测可见内存约 **1771 MiB（约 1.7 GiB，无 swap）**，这是 Linux 运行环境的实际可用物理内存统计口径，不代表云实例配置不足；全部性能与资源指标均按运行期间实际采集的 OS/应用指标计算，绝对吞吐只在本环境内比较。
2. 两个应用**依次运行**，任一时刻只有一个版本占用资源；本实验不反映二者共存时的竞争。
3. `Authorization` 是**受控实验身份头**（严格解析 + 归属校验，无签名），由内网使用，**不等同生产认证**。
4. 统计窗口只覆盖 120 s 稳态，Ramp-up 10 s 按定义剔除；EXPLAIN 的 `rows` 是优化器估算行数，未做 `EXPLAIN ANALYZE`。
5. 同一天三个批次的采集条件并不相同：归档批 `r20261213_1710` 的 JMeter 实际运行于 JDK 21、无独立预热时段、同版本五档复用同一容器且无 meta.json；中间批 `r20261213_1932` 预热 30 s、每档重启且 Flux 未完成；2026-12-13 当日只有 `r20261213_2047` 满足当前正式协议。2026-12-17 按同一协议新增 `r20261217_repeat02`、`r20261217_repeat03` 后，满足正式协议的有效轮次为三轮（n=3，30 个有效窗口）；三轮同顺序（先 JPA 后 WebFlux，未随机化）、两轮同日一轮隔 4 日，属本轮局限。中间批高并发吞吐腰斩现象已做多组受控对照但**未定位**；1710 与 2047 的偏差仅作描述性对照（JPA 吞吐 −3.16%～−1.22%，WebFlux −5.73%～+0.29%），不构成统计显著性检验。2026-12-17 执行期间因 B 机公网 22 端口外部 SSH 尝试触发 sshd MaxStartups 限流，A→B 管理连接两次被重置，相关中止尝试已归档为 INCOMPLETE 并在干净状态重跑。详见 `06_文档/07_波动与协议修订.md`、`06_文档/实验重复性分析.md`、`06_文档/三轮实验波动与稳定性分析.md` 与 `05_结果数据/异常与中止记录/README.md`。
6. 监控采集了 Micrometer/Prometheus 暴露的 Gauge/Counter；WebFlux 的 R2DBC 连接池 pending/acquired 与 JPA 的 Tomcat busy 线程已覆盖。未采集 JPA/Druid 连接池等待队列与连接池获取等待时间、Netty EventLoop 队列、线程栈、GC 日志与停顿分布、C 机 mysqld 进程级 CPU；C 机 `slow_query_log=OFF`，慢查询结论为**未测量**。`mysql_global_status_questions` 是**全局近似指标**（含事务控制、exporter 与维护语句），不得当作业务 SQL 条数。
7. **两个远程 Git 地址未提供/未授权（BLOCKED）**：三个工程只有本地仓库与 commit hash，不得编造地址或推送课程上游仓库。
8. 最终门禁区分 PASS / DEVIATION / BLOCKED / NOT_RUN / FAIL；当前门禁为 **PASS 24 / DEVIATION 0 / BLOCKED 1 / NOT_RUN 0 / FAIL 0**（另 3 项远程实测单列 NOT_RUN）。只要两个远程 Git 地址未解决，就不宣称"全部手册要求 PASS"或"提交包完全符合手册"。
