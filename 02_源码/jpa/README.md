# productdemojpa · 实验五 JPA 基线版本

Spring MVC + Spring Data JPA 实现的商品查询服务，是实验五与 WebFlux/R2DBC 版本做性能对比的**基线版本**。

## 技术栈（当前实际配置）

| 项 | 值 |
| --- | --- |
| 语言 / 编译目标 | Java 17（`java.version=17`，`maven.compiler.release=17`） |
| 框架 | Spring Boot 4.1.2 |
| Web | Spring MVC（`spring-boot-starter-web`，Servlet 容器） |
| 持久层 | Spring Data JPA + Hibernate，`PRODUCTDEMOJPA_JPA=separate` 分离查询模式 |
| 连接池 | Druid（`druid-spring-boot-4-starter`），initial/min 3、max 30 |
| 数据库 | MySQL 8.0.46（C 机容器 `lab5-mysql`），驱动 `mysql-connector-j` |
| 监控 | Micrometer + Prometheus（`/actuator/prometheus`）、`spring-boot-starter-actuator` |

## 正式接口

实验五**必测接口只有一个**：`GET /products/{id}`。带受控实验身份头（`Authorization`，JSON 含 `departId`）返回商品详情、活动价格与关联商品，统一响应体为 `{"errno":0,"errmsg":"Success","data":{...}}`。14 个契约用例覆盖平台身份、本店铺/跨店铺、无身份、不存在商品等场景，逐项断言预期 HTTP 状态码与 errno。

> 身份头是**受控实验身份解析**输入，不是生产认证机制；解析启用了 `FAIL_ON_TRAILING_TOKENS` 与严格重复字段检测，并有对应单元测试。

其他演示端点、管理端接口不属于实验五的必测接口，本文档不把它们列为对比实验内容。

## 当前实验数据库连接配置

`src/main/resources/application.yaml` 中连接信息全部由环境变量注入，仓库内**不留任何真实口令**：

```yaml
spring.datasource.url = jdbc:mysql://${DB_HOST}:${DB_PORT:3306}/${DB_NAME:oomall_demo}?serverTimezone=Asia/Shanghai...
spring.datasource.username = ${DB_USERNAME:demouser}
spring.datasource.password = ${DB_PASSWORD}
```

变量名与 `.env.example`、`deploy/03-setup-C.sh`、`deploy/06-import-db.sh`、`deploy/05-deploy-B.sh` 完全一致（不再使用 `DB_PASS`）。实际连接目标：C 机 `172.31.6.225:3306` 的 `oomall_demo` 库。

## 构建

```bash
# 需要 JDK 17（A 机 /usr/lib/jvm/java-17-openjdk-amd64）、Maven 3.6.3
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
mvn -B clean install -Ddockerfile.skip=true
```

`clonefactory` 需先 `mvn install` 进本地仓库；根目录 `deploy/build-all.sh` 已按 clonefactory → jpa → webflux 顺序构建，**不跳过测试**。

## 运行测试

```bash
mvn -B test
```

身份解析、DAO 与控制器均有单元测试；`deploy/build-all.sh` 会输出 surefire 汇总。

## 容器部署

容器由根目录 `deploy/` 脚本统一部署，本工程不直接管理容器生命周期：

- `deploy/05-deploy-B.sh`：在 B 机**只创建不启动** `lab5-jpa`(8081) 与 `lab5-flux`(8082)；
- `deploy/bench/run_one.sh`：每档压测前断言只运行一个应用容器，同一版本 5 档复用同一 JVM；
- 镜像 `eclipse-temurin:17-jre`；JVM `-Xms512m -Xmx512m -XX:+UseG1GC -Duser.timezone=Asia/Shanghai -Dfile.encoding=UTF-8`；
- 口令由 `DB_PASSWORD` 环境变量注入（Dockerfile 已改为运行时注入，不写入镜像）。

`Dockerfile` 的 `CMD` 为 shell 形式以便 `${DB_PASSWORD}` 在容器启动时展开；基础镜像与两工程的 Java 17 编译目标一致。

**详细部署、压测、统计口径与门禁以根目录 `08_部署与运行手册.md` 为准。**
