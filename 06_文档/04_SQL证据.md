# 04 SQL 证据

本文回答一个容易被误读的问题：**一次业务请求到底向数据库发出多少条业务 SELECT**，以及两个版本的 SQL 是否"一致"。

结论先给：

- 两版本在 **6 个用例下业务 SELECT 条数逐项相同**（4/4/1/1/4/3），HTTP 状态码与 errno 也逐项相同；
- 但 **SQL 文本并不相同**（JPA 为 Hibernate 生成的别名 SQL，WebFlux 为 R2DBC 手写/框架拼接 SQL），事务控制语句数也不同（JPA 5 条、WebFlux 2 条）；
- 因此只能说"**查询条数与语义对应一致**"，不能说"SQL 逐字相同"；也**不能用全局 Questions 计数代替业务 SELECT 条数**。

## 一、本轮采集方法（r20261213_2047 之后，21:38 采集）

工具：`deploy/tools/sql_evidence.py`，在 C 机上运行；原始产物 `05_结果数据/SQL证据/`。

每个用例 × 每个版本：

1. `SET GLOBAL general_log=0` → `log_output='TABLE'` → `TRUNCATE mysql.general_log` → `general_log=1`；
2. 发**一次** `GET /products/{id}`，带受控实验身份头 `Authorization: {"id":1,"name":"admin","departId":...}`；
3. 立即 `SET GLOBAL general_log=0`（**抓完必须关**，否则每次请求都要写一张表，会污染压测）；
4. 从 `mysql.general_log` 只取 `user_host LIKE '%demouser%'` 的应用连接行，按首关键字分类：`business_select` / `txn_control` / `pool_validation` / `other`，并保存 SQL 原文。

**部署协议合规**：两版本严格依次运行。第一轮只启 `lab5-jpa`（8081）抓 6 个用例 → `sql_jpa.json`；停掉后第二轮只启 `lab5-flux`（8082）抓同样 6 个用例 → `sql_flux.json`；任何时刻 B 机上只有一个应用容器在运行。两轮由 `deploy/tools/sql_merge.py` 合并成 `sql_evidence.json` 并给出逐项断言，合并脚本不修改两轮原始文件。

## 二、6 用例逐项结果

| 用例 | 商品 id | departId | 场景 | JPA SELECT | Flux SELECT | 状态码 | errno | 条数一致 | 文本一致 |
|---|---|---|---|---|---|---|---|---|---|
| platform-any | 1550 | 0 | 平台管理员查任意店铺商品（9 条关联） | 4 | 4 | 200 | 0 | 是 | 否 |
| own-shop | 1550 | 10 | 店铺 10 管理员查本店商品 | 4 | 4 | 200 | 0 | 是 | 否 |
| cross-shop | 1550 | 3 | 越权查店铺 10 的商品 | 1 | 1 | 403 | 17 | 是 | 否 |
| not-exist | 99999999 | 0 | 商品不存在 | 1 | 1 | 404 | 4 | 是 | 否 |
| no-active-onsale | 2449 | 1 | 商品存在但无有效在售 | 4 | 4 | 200 | 0 | 是 | 否 |
| empty-relation | 2607 | 5 | 商品有在售但无关联商品 | 3 | 3 | 200 | 0 | 是 | 否 |

汇总（`sql_evidence.json` 的 `summary`）：`cases=6`、`same_select_count=6`、`same_status=6`、`same_errno=6`、`same_select_text=0`、`errors=0`。

越权、商品不存在分支会**提前返回**（1 条 SELECT）；无关联商品时跳过最后一条关联商品查询（3 条 SELECT）；无有效在售记录时仍继续执行关联关系及关联商品查询（4 条 SELECT）。这与两版本的实现逻辑一致，不是数据缺失。

## 三、为什么文本不同、事务控制语句数不同

以 `platform-any`（商品 1550）为例，两版本都是 4 条业务 SELECT，顺序与语义一一对应：

| # | JPA（separate，Hibernate 生成） | WebFlux（R2DBC） |
|---|---|---|
| ① | `select pp1_0.id,... from goods_product pp1_0 where pp1_0.id=1550` | ``SELECT `goods_product`.* FROM `goods_product` WHERE `goods_product`.`id` = 1550 LIMIT 2`` |
| ② | `select osp1_0... from goods_onsale osp1_0 where osp1_0.product_id=1550 and begin_time<... and end_time>... order by ... limit 100` | `SELECT * FROM goods_onsale WHERE product_id = 1550 AND begin_time < ... AND end_time > ... ORDER BY end_time DESC LIMIT 100` |
| ③ | `select gp1_0... from goods_goods gp1_0 where gp1_0.product_id=1550 order by gp1_0.id` | ``SELECT `goods_goods`.... FROM `goods_goods` WHERE `goods_goods`.`product_id` = 1550 ORDER BY `goods_goods`.`id` ASC`` |
| ④ | `select pp1_0... from goods_product pp1_0 where pp1_0.id in (4971,...,2079) order by pp1_0.id` | `SELECT * FROM goods_product WHERE id IN (4971, ..., 2079) ORDER BY id` |

事务控制语句（同一用例）：

- JPA / Druid：`SET SESSION TRANSACTION READ ONLY`、`SET autocommit=0`、`COMMIT`、`SET autocommit=1`、`SET SESSION TRANSACTION READ WRITE`（**5 条**）；
- WebFlux / r2dbc-pool：`START TRANSACTION READ ONLY`、`COMMIT`（**2 条**）。

这说明 `mysql_global_status_questions` 之类的**全局计数器**包含事务控制语句、连接池保活/校验语句以及 mysqld_exporter 自己的查询，把它的增量除以请求数得到的"语句/请求"不是业务 SELECT 条数；报告中的"全局语句/请求"字段因此只作旁证，不作为 SQL 等价性的依据。

## 四、执行计划（EXPLAIN，归档批次实测）

| 语句 | type | key | 估算行数 | Extra |
|---|---|---|---|---|
| ① 商品主表 | const | PRIMARY | 1 | NULL |
| ② 在售表 | ref | `goods_onsale_goods_product_id_fk` | 1 | Using where; Using filesort |
| ③ 关联关系表 | ref | `goods_goods_goods_product_id_fk` | 9 | NULL |
| ④ 关联商品本体 | range | PRIMARY | 9 | Using where |

四条语句分别走 const / ref / ref / range，估算扫描 1 至 9 行，**不是全表扫描**；`goods_onsale` 因按 `end_time` 排序出现 Using filesort，范围限于该商品的 1 行结果。

注意：EXPLAIN 的 `rows` 是优化器**估算值**，本轮未做 `EXPLAIN ANALYZE`，不能当作实际扫描行数。

## 五、历史证据（r20261213_1710，归档批次）

归档批次曾用同样思路对商品 1550 抓过一次 general_log，得到 JPA 4 条 / WebFlux 4 条业务 SELECT，并记录了 SQL 原文与上述执行计划；当时观测到全局 Questions 计数约 JPA 9.2 条/请求、WebFlux 6.2 条/请求（含事务控制语句），与本轮"JPA 的事务控制语句更多"一致。该批次数据保留在 `05_结果数据/recomputed/r20261213_1710/`，未被覆盖或删除。

## 六、复现命令

```bash
# B：只启一个应用（依次运行协议）
docker stop lab5-jpa-join lab5-flux >/dev/null 2>&1 || true; docker start lab5-jpa
# C：jpa 轮
MYSQL_PWD='<root 口令，从环境变量注入>' python3 /root/sql_evidence.py \
    /root/sql_jpa.json http://172.31.9.91:8081 http://172.31.9.91:8081 jpa
# B：切换
docker stop lab5-jpa; docker start lab5-flux
# C：flux 轮
MYSQL_PWD='...' python3 /root/sql_evidence.py \
    /root/sql_flux.json http://172.31.9.91:8082 http://172.31.9.91:8082 flux
# 本地合并
python deploy/tools/sql_merge.py sql_jpa.json sql_flux.json sql_evidence.json
```
