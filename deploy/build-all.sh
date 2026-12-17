#!/usr/bin/env bash
# ============================================================================
# 实验五 · 构建三个模块（不跳过测试）
#   用法（在 A 上）：BASE=/root/lab5r3 bash build-all.sh
#   环境：JAVA_HOME 默认 JDK17（与实验手册 A 机要求一致）；三个模块统一 java.version=17、
#         Spring Boot 4.1.2。若某模块在 17 下无法构建，脚本失败退出而不是降级。
#   产物：$SRC/jpa/target/*.jar、$SRC/webflux/target/*.jar
# ============================================================================
set -Eeuo pipefail
trap 'echo "[BUILD-FAIL] line $LINENO: $BASH_COMMAND" >&2' ERR

JAVA_HOME="${JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"
export JAVA_HOME
export PATH="$JAVA_HOME/bin:$PATH"
BASE="${BASE:-/root/lab5fix}"
MVN="${MVN:-mvn}"
# A 机不装 Docker（也不算压力测试机的一部分）。jpa 的 spotify dockerfile-maven-plugin
# 绑定在 pre-integration-test，执行 install 会尝试 docker build；跳过镜像构建，测试照跑。
MVN_ARGS="${MVN_ARGS:--Ddockerfile.skip=true}"

cd "$BASE" || { echo "源码根目录不存在：$BASE"; exit 1; }
SRC="$(ls -d "$BASE"/02_* | head -1)"
echo "SRC=$SRC"
echo "JAVA_HOME=$JAVA_HOME"
java -version 2>&1 | head -1
"$MVN" -v 2>&1 | head -1

for m in clonefactory jpa webflux; do
  echo "================ $m ================"
  cd "$SRC/$m"
  # clonefactory 需先装进本地仓库供另两个模块解析；install 同样会跑测试
  "$MVN" -B clean install $MVN_ARGS
  echo "---- $m OK ----"
done

echo "================ artifacts ================"
ls -l "$SRC"/jpa/target/*.jar "$SRC"/webflux/target/*.jar
sha256sum "$SRC"/jpa/target/*.jar "$SRC"/webflux/target/*.jar
echo "================ surefire 汇总 ================"
grep -h "Tests run" "$SRC"/clonefactory/target/surefire-reports/*.txt \
     "$SRC"/jpa/target/surefire-reports/*.txt \
     "$SRC"/webflux/target/surefire-reports/*.txt 2>/dev/null || echo "（无测试报告文件）"
