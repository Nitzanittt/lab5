package cn.edu.xmu.javaee.productdemo.controller;

import cn.edu.xmu.javaee.productdemo.common.ApiMessages;
import cn.edu.xmu.javaee.productdemo.common.ApiResponse;
import cn.edu.xmu.javaee.productdemo.common.ApiResponses;
import cn.edu.xmu.javaee.productdemo.common.ReturnNo;
import cn.edu.xmu.javaee.productdemo.config.RequestLocaleResolver;
import cn.edu.xmu.javaee.productdemo.config.ShopScopeResolver;
import cn.edu.xmu.javaee.productdemo.service.ProductService;
import cn.edu.xmu.javaee.productdemo.service.vo.CustomerProductVo;
import lombok.RequiredArgsConstructor;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

import java.time.Duration;
import java.util.Locale;

@RestController
@RequestMapping(value = "/products", produces = "application/json;charset=UTF-8")
@RequiredArgsConstructor
public class ProductController {

    private final ProductService productService;
    private final ApiMessages messages;
    private final RequestLocaleResolver localeResolver;
    private final ShopScopeResolver shopScopeResolver;

    /**
     * 管理员查询商品信息（实验五正式被测接口），店铺范围取自 Authorization 中的 departId。
     */
    @GetMapping("/{id}")
    public Mono<ResponseEntity<ApiResponse>> getProductById(@PathVariable Long id,
                                                            ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        Long shopId = shopScopeResolver.resolve(exchange);
        return productService.retrieveAdminProduct(shopId, id)
                .map(product -> ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), product));
    }

    @GetMapping
    public Mono<ResponseEntity<ApiResponse>> searchProductByName(@RequestParam String name,
                                                                 ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.retrieveCustomerProductsByName(name)
                .collectList()
                .map(products -> ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), products));
    }

    /**
     * WebFlux 流式响应示例：连接建立后逐条发送 SSE 事件，而不是先 collectList。
     */
    @GetMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<ServerSentEvent<CustomerProductVo>> streamProducts(@RequestParam String name) {
        return productService.retrieveCustomerProductsByName(name)
                .limitRate(5)
                .timeout(Duration.ofSeconds(10))
                .map(product -> ServerSentEvent.<CustomerProductVo>builder(product)
                        .id(String.valueOf(product.id()))
                        .event("product")
                        .build());
    }
}