package cn.edu.xmu.javaee.productdemojpa.util;

import cn.edu.xmu.javaee.core.exception.BusinessException;
import cn.edu.xmu.javaee.core.model.ReturnNo;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

/**
 * 受控实验身份头解析的契约测试（JPA 版本）。
 *
 * <p>这些用例与 WebFlux 版本 {@code AdminIdentityTest} 一一对应：
 * 同一输入在两侧必须得到相同的接受/拒绝结论。改动本类必须同步另一侧。</p>
 */
class AdminIdentityTest {

    private static void assertRejected(String authorization) {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> AdminIdentity.parse(authorization),
                "应被拒绝：" + authorization);
        assertEquals(ReturnNo.AUTH_NEED_LOGIN, ex.getErrno(),
                "错误码必须是 AUTH_NEED_LOGIN(15)：" + authorization);
    }

    @Test
    @DisplayName("请求头缺失、空串、全空白 → 401")
    void missingOrBlank() {
        assertRejected(null);
        assertRejected("");
        assertRejected("   ");
        assertRejected("\t\n");
    }

    @ParameterizedTest(name = "畸形输入被拒：{0}")
    @ValueSource(strings = {
            "{",                                   // 截断
            "{\"id\":2,\"departId\":0",            // 缺右括号
            "[1,2]",                               // 非对象
            "\"abc\"",                             // 字符串
            "123",                                 // 数字
            "null",                                // JSON null 字面量
            "{\"id\":2,\"departId\":0} extra",     // 尾随多余内容
            "{\"id\":2,\"departId\":0}{}",         // 尾随第二个对象
            "{\"id\":2,\"id\":2,\"departId\":0}",  // 重复 id
            "{\"id\":2,\"departId\":0,\"departId\":10}", // 重复 departId
            "{\"id\":2}",                          // 缺 departId（旧实现会默认成平台）
            "{\"departId\":0}",                    // 缺 id
            "{\"id\":null,\"departId\":0}",        // id 为 null
            "{\"id\":2,\"departId\":null}",        // departId 为 null
            "{\"id\":-1,\"departId\":0}",          // id 为负
            "{\"id\":2,\"departId\":-1}",          // departId 为负
            "{\"id\":2.0,\"departId\":0}",         // id 为小数
            "{\"id\":2,\"departId\":0.5}",         // departId 为小数
            "{\"id\":\"2\",\"departId\":0}",       // id 为字符串
            "{\"id\":0,\"departId\":0}",           // id 下界为 1
            "{\"id\":4294967296,\"departId\":0}",  // id 超出 unsigned int
            "{\"id\":2,\"departId\":4294967296}",  // departId 超出 unsigned int
            "{\"id\":99999999999999999999,\"departId\":0}" // 超出 long
    })
    void malformedRejected(String raw) {
        assertRejected(raw);
    }

    @Test
    @DisplayName("平台管理员：departId=0")
    void platformAdmin() throws Exception {
        AdminIdentity.Token t = AdminIdentity.parse("{\"id\":2,\"name\":\"admin2\",\"departId\":0}");
        assertEquals(2L, t.userId());
        assertEquals(0L, t.departId());
        assertEquals(AdminIdentity.PLATFORM_DEPART_ID, t.departId());
    }

    @Test
    @DisplayName("店铺管理员：departId=10")
    void shopAdmin() throws Exception {
        AdminIdentity.Token t = AdminIdentity.parse("{\"id\":2,\"name\":\"admin2\",\"departId\":10}");
        assertEquals(2L, t.userId());
        assertEquals(10L, t.departId());
    }

    @Test
    @DisplayName("边界值：id=1、id=4294967295、departId=4294967295 均接受")
    void boundaryAccepted() throws Exception {
        assertEquals(1L, AdminIdentity.parse("{\"id\":1,\"departId\":0}").userId());
        assertEquals(4294967295L, AdminIdentity.parse("{\"id\":4294967295,\"departId\":0}").userId());
        assertEquals(4294967295L, AdminIdentity.parse("{\"id\":2,\"departId\":4294967295}").departId());
    }
}
