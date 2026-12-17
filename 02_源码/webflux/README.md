# productdemo-webflux-r2dbc · 实验五响应式版本

Spring WebFlux + Spring Data R2DBC 实现的商品查询服务，与 `../jpa` 的 Spring MVC + Spring Data JPA 版本做同机、同库、同负载的性能对比。

## 技术栈（当前实际配置）

| 项 | 值 |
| --- | --- |
| 语言 / 编译目标 | Java 17（`java.version=17`） |
| 框架 | Spring Boot 4.1.2 |
| Web | Spring WebFlux / Reactor Netty |
| 持久层 | Spring Data R2DBC + `io.asyncer:r2dbc-mysql` |
| 连接池 | `r2dbc-pool`，initial/min 3、max 30（与 JPA 侧 Druid 一一对应） |
| 数据库 | MySQL 8.0.46（C 机 `lab5-mysql` 容器） |
| 监控 | Micrometer + Prometheus（`/actuator/prometheus`）、actuator |

数据库访问**全链路非阻塞**：不使用 JDBC、JPA、Druid 或 Servlet 容器。表结构与数据由实验三原始 `product.sql` 建立，`spring.sql.init.mode=never`，应用启动不执行建表脚本。

## 正式接口

实验五**必测接口只有一个**：`GET /products/{id}`。带受控实验身份头（`Authorization`，JSON 含 `departId`）返回商品详情、活动价格与关联商品，统一响应体为 `{"errno":0,"errmsg":"Success","data":{...}}`。

`deploy/bench/contract.py` 的 14 个用例中，本版本与 JPA 版本在预期状态码、errno、errmsg 和响应体 SHA-256 上逐项一致；`05_结果数据/SQL证据/` 的 general_log 实测显示两版本业务 SELECT **条数一致、文本不同**，事务控制语句数不同（这属于框架差异，不改变契约结论）。

> 身份头是受控实验身份解析输入，不是生产认证机制；解析启用了 `FAIL_ON_TRAILING_TOKENS` 与严格重复字段检测，并有对应单元测试。

仓库内其他演示端点（SSE、函数式路由、管理端 CRUD 等）**不是实验五的必测接口**，不参与两版本性能对比；本文不把旧版 README 中列出的 `504 响应式查询超时` 等当前未启用的行为写成现状。

## 当前实验数据库连接配置

`src/main/resources/application.yaml` 中连接信息全部由环境变量注入，仓库内**不留任何真实口令**：

```yaml
spring.r2dbc.url = r2dbc:mysql://${DB_HOST}:${DB_PORT:3306}/${DB_NAME:oomall_demo}?serverZoneId=Asia/Shanghai
spring.r2dbc.username = ${DB_USERNAME:demouser}
spring.r2dbc.password = ${DB_PASSWORD}
```

变量名与 `.env.example`、`deploy/03-setup-C.sh`、`deploy/06-import-db.sh`、`deploy/05-deploy-B.sh` 完全一致。实际连接目标：C 机 `172.31.6.225:3306` 的 `oomall_demo` 库，与 JPA 版本**同一实例、同一库**。

## 构建与测试

```bash
# 需要 JDK 17、Maven 3.6.3；clonefactory 需先 install
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
mvn -B clean install -Ddockerfile.skip=true
mvn -B test
```

根目录 `deploy/build-all.sh` 按 clonefactory → jpa → webflux 顺序构建，**不跳过测试**。

## 容器部署

容器由根目录 `deploy/` 脚本统一部署：`05-deploy-B.sh` 只创建不启动 `lab5-flux`(8082)；`bench/run_one.sh` 每档只启动一个应用容器。镜像 `eclipse-temurin:17-jre`，JVM 参数与 JPA 版本完全一致，口令由 `DB_PASSWORD` 注入。

**详细部署、压测、统计口径与门禁以根目录 `08_部署与运行手册.md` 为准。**
