package cn.edu.xmu.javaee.productdemojpa.util;

import cn.edu.xmu.javaee.core.exception.BusinessException;
import cn.edu.xmu.javaee.core.model.ReturnNo;
import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.json.JsonMapper;

/**
 * 管理员身份的严格解析器。
 *
 * <p>实验五的受控实验身份由请求头 {@code Authorization} 携带，内容是一个 JSON 对象，
 * 形如 {@code {"id":2,"name":"admin2","departId":0}}。实验环境没有独立的认证网关，
 * 因此该请求头是"受控实验身份"而不是生产级凭证：信任边界是实验内网，
 * 归属校验的正确性依赖本类把身份字段解析得足够严格。</p>
 *
 * <p>契约（WebFlux 版本必须逐条一致）：</p>
 * <ul>
 *   <li>请求头缺失或全空白 → {@link ReturnNo#AUTH_NEED_LOGIN}</li>
 *   <li>不是合法 JSON 对象、存在重复键、尾随多余内容 → AUTH_NEED_LOGIN</li>
 *   <li>{@code id} 缺失、为 null、非整数、越界（不在 1..4294967295）→ AUTH_NEED_LOGIN</li>
 *   <li>{@code departId} 缺失、为 null、非整数、负数、越界（不在 0..4294967295）→ AUTH_NEED_LOGIN</li>
 * </ul>
 *
 * <p>关键点：{@code departId} 必须显式给出。缺失时不再默认成平台身份，
 * 否则任何客户端删掉一个字段就能拿到平台级权限。</p>
 *
 * @author 实验五整改
 */
public final class AdminIdentity {

    /** 平台管理员的 departId。只能由请求头显式声明，不能由缺省值推导。 */
    public static final long PLATFORM_DEPART_ID = 0L;

    /** goods_product.shop_id / id 均为 INT UNSIGNED，取值上限与之对齐。 */
    private static final long UNSIGNED_INT_MAX = 4294967295L;

    /**
     * 解析器约束（两个版本必须逐条一致）：
     * <ul>
     *   <li>{@code STRICT_DUPLICATE_DETECTION}：{"id":1,"departId":0,"departId":3} 拒绝，不能取后者</li>
     *   <li>{@code FAIL_ON_TRAILING_TOKENS}：{"id":2,"departId":0} extra 拒绝，不能只读第一个对象</li>
     * </ul>
     * 这两个开关都有单元测试覆盖（见 src/test），不是注释声明。
     */
    private static final ObjectMapper MAPPER = JsonMapper.builder()
            .enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();

    private AdminIdentity() {
    }

    /**
     * 解析后的身份。
     *
     * @param userId   用户 id
     * @param departId 所属店铺 id，0 表示平台
     */
    public record Token(long userId, long departId) {
    }

    /**
     * 严格解析请求头。任何不合法输入都抛 {@link ReturnNo#AUTH_NEED_LOGIN}。
     *
     * @param authorization Authorization 请求头的原始值
     * @return 解析后的身份
     * @throws BusinessException 身份缺失或非法
     */
    public static Token parse(String authorization) throws BusinessException {
        if (authorization == null || authorization.isBlank()) {
            throw needLogin();
        }
        JsonNode root;
        try {
            root = MAPPER.readTree(authorization);
        } catch (Exception ex) {
            // 畸形 JSON、重复键、尾随内容都走这里
            throw needLogin();
        }
        if (root == null || !root.isObject()) {
            throw needLogin();
        }
        long userId = requireUnsigned(root.get("id"), 1);
        long departId = requireUnsigned(root.get("departId"), 0);
        return new Token(userId, departId);
    }

    /**
     * 读取一个必须存在、必须是整数、必须落在给定下界与 UNSIGNED INT 上界之间的字段。
     */
    private static long requireUnsigned(JsonNode node, long lowerBound) {
        if (node == null || node.isNull() || !node.isIntegralNumber()) {
            throw needLogin();
        }
        if (!node.canConvertToLong()) {
            // 超出 long 范围的整数（例如 99999999999999999999）
            throw needLogin();
        }
        long value = node.longValue();
        if (value < lowerBound || value > UNSIGNED_INT_MAX) {
            throw needLogin();
        }
        return value;
    }

    private static BusinessException needLogin() {
        return new BusinessException(ReturnNo.AUTH_NEED_LOGIN, "Need login");
    }
}
