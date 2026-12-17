package cn.edu.xmu.javaee.productdemo.config;

import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;

/**
 * 从 Authorization 请求头解析管理员所属店铺，与实验三的管理员身份机制一致。
 * departId 为 0 表示平台管理员，且必须由请求头显式声明。
 *
 * <p>解析与校验全部委托给 {@link AdminIdentity}，不再使用正则扫描字符串，
 * 以保证不规范输入下的行为与 Spring MVC 版本一致。</p>
 */
@Component
public class ShopScopeResolver {

    /**
     * @param exchange 当前请求
     * @return 管理员所属店铺 id，0 表示平台
     */
    public Long resolve(ServerWebExchange exchange) {
        String authorization = exchange.getRequest().getHeaders().getFirst("Authorization");
        return AdminIdentity.parse(authorization).departId();
    }
}
