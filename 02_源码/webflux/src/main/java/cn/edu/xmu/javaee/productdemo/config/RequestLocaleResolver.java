package cn.edu.xmu.javaee.productdemo.config;

import org.springframework.http.HttpHeaders;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.server.ServerRequest;
import org.springframework.web.server.ServerWebExchange;

import java.util.List;
import java.util.Locale;

/**
 * 从请求头 Accept-Language 中解析本次请求使用的 Locale。
 */
@Component
public class RequestLocaleResolver {

    public Locale resolve(ServerWebExchange exchange) {
        return resolve(exchange.getRequest().getHeaders());
    }

    public Locale resolve(ServerRequest request) {
        return resolve(request.headers().asHttpHeaders());
    }

    public Locale resolve(HttpHeaders headers) {
        List<Locale> locales = headers.getAcceptLanguageAsLocales();
        return locales.stream()
                .filter(locale -> !"*".equals(locale.getLanguage()))
                .findFirst()
                .orElseGet(Locale::getDefault);
    }
}