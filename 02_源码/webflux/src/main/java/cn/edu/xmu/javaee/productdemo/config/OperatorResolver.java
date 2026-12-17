package cn.edu.xmu.javaee.productdemo.config;

import org.springframework.http.HttpHeaders;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.server.ServerRequest;
import org.springframework.web.server.ServerWebExchange;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

@Component
public class OperatorResolver {

    private static final Pattern JSON_NAME = Pattern.compile("\"name\"\\s*:\\s*\"([^\"]+)\"");
    private static final String DEFAULT_OPERATOR = "system";

    public String resolve(ServerWebExchange exchange) {
        return resolve(exchange.getRequest().getHeaders());
    }

    public String resolve(ServerRequest request) {
        return resolve(request.headers().asHttpHeaders());
    }

    private String resolve(HttpHeaders headers) {
        String explicit = headers.getFirst("X-User-Name");
        if (explicit != null && !explicit.isBlank()) {
            return explicit;
        }
        String authorization = headers.getFirst("Authorization");
        if (authorization != null) {
            Matcher matcher = JSON_NAME.matcher(authorization);
            if (matcher.find()) {
                return matcher.group(1);
            }
        }
        return DEFAULT_OPERATOR;
    }
}