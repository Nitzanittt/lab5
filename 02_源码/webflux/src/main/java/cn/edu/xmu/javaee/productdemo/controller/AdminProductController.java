package cn.edu.xmu.javaee.productdemo.controller;

import cn.edu.xmu.clonefactory.util.CloneFactory;
import cn.edu.xmu.javaee.productdemo.common.ApiMessages;
import cn.edu.xmu.javaee.productdemo.common.ApiResponse;
import cn.edu.xmu.javaee.productdemo.common.ApiResponses;
import cn.edu.xmu.javaee.productdemo.common.ReturnNo;
import cn.edu.xmu.javaee.productdemo.config.CreateGroup;
import cn.edu.xmu.javaee.productdemo.config.OperatorResolver;
import cn.edu.xmu.javaee.productdemo.config.RequestLocaleResolver;
import cn.edu.xmu.javaee.productdemo.config.UpdateGroup;
import cn.edu.xmu.javaee.productdemo.controller.dto.ProductRequest;
import cn.edu.xmu.javaee.productdemo.service.ProductService;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductCommand;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;

import java.util.Locale;

@RestController
@RequestMapping(value = "/shops/{shopId}/products", produces = "application/json;charset=UTF-8")
@RequiredArgsConstructor
public class AdminProductController {

    private final ProductService productService;
    private final ApiMessages messages;
    private final OperatorResolver operatorResolver;
    private final RequestLocaleResolver localeResolver;

    @PostMapping
    public Mono<ResponseEntity<ApiResponse>> createDraft(
            @PathVariable Long shopId,
            @Validated(CreateGroup.class) @RequestBody ProductRequest request,
            ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.createProduct(shopId, ProductRequestMapper.toCommand(request), operatorResolver.resolve(exchange))
                .map(product -> ApiResponses.of(ReturnNo.CREATED,
                        messages.get(ReturnNo.CREATED, locale), product));
    }

    @GetMapping("/{id}")
    public Mono<ResponseEntity<ApiResponse>> getProductById(@PathVariable Long shopId,
                                                            @PathVariable Long id,
                                                            ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.retrieveProduct(shopId, id)
                .map(product -> ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), product));
    }

    @GetMapping
    public Mono<ResponseEntity<ApiResponse>> searchProductByName(@PathVariable Long shopId,
                                                                 @RequestParam String name,
                                                                 ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.retrieveProductsByName(shopId, name)
                .collectList()
                .map(products -> ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), products));
    }

    @PutMapping("/{id}")
    public Mono<ResponseEntity<ApiResponse>> modifyProduct(
            @PathVariable Long shopId,
            @PathVariable Long id,
            @Validated(UpdateGroup.class) @RequestBody ProductRequest request,
            ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.modifyProduct(shopId, id, ProductRequestMapper.toCommand(request), operatorResolver.resolve(exchange))
                .thenReturn(ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), null));
    }

    @DeleteMapping("/{id}")
    public Mono<ResponseEntity<ApiResponse>> deleteProduct(@PathVariable Long shopId,
                                                           @PathVariable Long id,
                                                           ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return productService.deleteProduct(shopId, id)
                .thenReturn(ApiResponses.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), null));
    }

}