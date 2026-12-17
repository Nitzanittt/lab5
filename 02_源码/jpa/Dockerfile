# 私有镜像
# 与本次实际部署镜像一致：eclipse-temurin 17 JRE（两工程 java.version=17）
FROM eclipse-temurin:17-jre
MAINTAINER mingqiu mingqiu@xmu.edu.cn
WORKDIR /app
ARG JAR_FILE
ADD ${JAR_FILE} /app/app.jar
EXPOSE 8080
# 口令不写入镜像：运行时用 -e DB_PASSWORD=... 注入；
# 这里用 shell 形式的 CMD，才能让 ${VAR} 在容器启动时展开（exec 形式不会展开）。
CMD java -jar app.jar \
    --spring.datasource.url=jdbc:mysql://${DB_HOST:-mysql}:${DB_PORT:-3306}/${DB_NAME:-oomall_demo}?serverTimezone=Asia/Shanghai \
    --spring.datasource.username=${DB_USERNAME:-demouser} \
    --spring.datasource.password=${DB_PASSWORD}
