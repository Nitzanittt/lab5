package cn.edu.xmu.javaee.productdemo.router;

import cn.edu.xmu.javaee.productdemo.common.ApiMessages;
import cn.edu.xmu.javaee.productdemo.common.ApiResponse;
import cn.edu.xmu.javaee.productdemo.common.ApiResponses;
import cn.edu.xmu.javaee.productdemo.common.BusinessException;
import cn.edu.xmu.javaee.productdemo.common.ReturnNo;
import cn.edu.xmu.javaee.productdemo.config.CreateGroup;
import cn.edu.xmu.javaee.productdemo.config.OperatorResolver;
import cn.edu.xmu.javaee.productdemo.config.RequestLocaleResolver;
import cn.edu.xmu.javaee.productdemo.config.UpdateGroup;
import cn.edu.xmu.javaee.productdemo.controller.ProductRequestMapper;
import cn.edu.xmu.javaee.productdemo.controller.dto.ProductRequest;
import cn.edu.xmu.javaee.productdemo.service.ProductService;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductCommand;
import cn.edu.xmu.javaee.productdemo.service.vo.CustomerProductVo;
import jakarta.validation.ConstraintViolation;
import jakarta.validation.Validator;
import lombok.RequiredArgsConstructor;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.reactive.function.server.RouterFunction;
import org.springframework.web.reactive.function.server.RouterFunctions;
import org.springframework.web.reactive.function.server.ServerRequest;
import org.springframework.web.reactive.function.server.ServerResponse;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

import java.time.Duration;
import java.util.Locale;
import java.util.Set;

/**
 * 使用 RouterFunction 实现与注解式 Controller 等价的商品 API。
 *
 * <p>所有路径都增加 /functional 前缀，避免与注解式 Controller 的映射冲突。</p>
 */
@Configuration
@RequiredArgsConstructor
public class ProductRouterConfig {

    private final ProductService productService;
    private final ApiMessages messages;
    private final RequestLocaleResolver localeResolver;
    private final OperatorResolver operatorResolver;
    private final Validator validator;

    @Bean
    public RouterFunction<ServerResponse> productFunctionalRoutes() {
        return RouterFunctions.route()
                // 更具体的路径必须放在 /{id} 之前
                .GET("/functional/products/stream", this::streamProducts)
                .GET("/functional/products", this::searchProducts)
                .GET("/functional/products/{id}", this::getProduct)
                .POST("/functional/shops/{shopId}/products", this::createProduct)
                .GET("/functional/shops/{shopId}/products", this::searchAdminProducts)
                .GET("/functional/shops/{shopId}/products/{id}", this::getAdminProduct)
                .PUT("/functional/shops/{shopId}/products/{id}", this::modifyProduct)
                .DELETE("/functional/shops/{shopId}/products/{id}", this::deleteProduct)
                .build();
    }

    private Mono<ServerResponse> getProduct(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long id = Long.valueOf(request.pathVariable("id"));
        return guard(productService.retrieveCustomerProduct(id)
                .map(product -> ApiResponse.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), product))
                .flatMap(body -> respond(HttpStatus.OK, body)), locale);
    }

    private Mono<ServerResponse> searchProducts(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        String name = request.queryParam("name").orElse(null);
        if (name == null || name.isBlank()) {
            return validationError(locale, messages.get(ReturnNo.PARAMETER_MISSED, locale));
        }
        return guard(productService.retrieveCustomerProductsByName(name)
                .collectList()
                .map(products -> ApiResponse.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), products))
                .flatMap(body -> respond(HttpStatus.OK, body)), locale);
    }

    private Mono<ServerResponse> streamProducts(ServerRequest request) {
        String name = request.queryParam("name").orElse(null);
        if (name == null || name.isBlank()) {
            Locale locale = localeResolver.resolve(request);
            return validationError(locale, messages.get(ReturnNo.PARAMETER_MISSED, locale));
        }

        Flux<ServerSentEvent<CustomerProductVo>> events = productService
                .retrieveCustomerProductsByName(name)
                .limitRate(8)
                .timeout(Duration.ofSeconds(10))
                .map(product -> ServerSentEvent.<CustomerProductVo>builder(product)
                        .id(String.valueOf(product.id()))
                        .event("product")
                        .build());

        return ServerResponse.ok()
                .contentType(MediaType.TEXT_EVENT_STREAM)
                .body(events, ServerSentEvent.class);
    }

    private Mono<ServerResponse> createProduct(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long shopId = Long.valueOf(request.pathVariable("shopId"));

        return request.bodyToMono(ProductRequest.class)
                .flatMap(dto -> {
                    Set<ConstraintViolation<ProductRequest>> violations =
                            validator.validate(dto, CreateGroup.class);
                    if (!violations.isEmpty()) {
                        return validationError(locale,
                                violations.iterator().next().getMessage());
                    }

                    ProductCommand command = ProductRequestMapper.toCommand(dto);
                    return guard(productService.createProduct(shopId, command, operatorResolver.resolve(request))
                            .map(product -> ApiResponse.of(ReturnNo.CREATED,
                                    messages.get(ReturnNo.CREATED, locale), product))
                            .flatMap(body -> respond(HttpStatus.CREATED, body)), locale);
                });
    }

    private Mono<ServerResponse> getAdminProduct(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long shopId = Long.valueOf(request.pathVariable("shopId"));
        Long id = Long.valueOf(request.pathVariable("id"));

        return guard(productService.retrieveProduct(shopId, id)
                .map(product -> ApiResponse.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), product))
                .flatMap(body -> respond(HttpStatus.OK, body)), locale);
    }

    private Mono<ServerResponse> searchAdminProducts(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long shopId = Long.valueOf(request.pathVariable("shopId"));
        String name = request.queryParam("name").orElse(null);
        if (name == null || name.isBlank()) {
            return validationError(locale, messages.get(ReturnNo.PARAMETER_MISSED, locale));
        }

        return guard(productService.retrieveProductsByName(shopId, name)
                .collectList()
                .map(products -> ApiResponse.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), products))
                .flatMap(body -> respond(HttpStatus.OK, body)), locale);
    }

    private Mono<ServerResponse> modifyProduct(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long shopId = Long.valueOf(request.pathVariable("shopId"));
        Long id = Long.valueOf(request.pathVariable("id"));

        return request.bodyToMono(ProductRequest.class)
                .flatMap(dto -> {
                    Set<ConstraintViolation<ProductRequest>> violations =
                            validator.validate(dto, UpdateGroup.class);
                    if (!violations.isEmpty()) {
                        return validationError(locale,
                                violations.iterator().next().getMessage());
                    }

                    ProductCommand command = ProductRequestMapper.toCommand(dto);
                    return guard(productService.modifyProduct(
                                    shopId, id, command, operatorResolver.resolve(request))
                            .thenReturn(ApiResponse.of(ReturnNo.OK,
                                    messages.get(ReturnNo.OK, locale), null))
                            .flatMap(body -> respond(HttpStatus.OK, body)), locale);
                });
    }

    private Mono<ServerResponse> deleteProduct(ServerRequest request) {
        Locale locale = localeResolver.resolve(request);
        Long shopId = Long.valueOf(request.pathVariable("shopId"));
        Long id = Long.valueOf(request.pathVariable("id"));

        return guard(productService.deleteProduct(shopId, id)
                .thenReturn(ApiResponse.of(ReturnNo.OK, messages.get(ReturnNo.OK, locale), null))
                .flatMap(body -> respond(HttpStatus.OK, body)), locale);
    }

    private Mono<ServerResponse> respond(HttpStatus status, ApiResponse body) {
        return ServerResponse.status(status)
                .contentType(ApiResponses.JSON_UTF8)
                .bodyValue(body);
    }

    private Mono<ServerResponse> validationError(Locale locale, String message) {
        return ServerResponse.badRequest()
                .contentType(ApiResponses.JSON_UTF8)
                .bodyValue(ApiResponse.of(ReturnNo.FIELD_NOTVALID, message));
    }

    private Mono<ServerResponse> guard(Mono<ServerResponse> response, Locale locale) {
        return response.onErrorResume(BusinessException.class, error -> {
            ReturnNo code = error.getReturnNo();
            return ServerResponse.status(code.status())
                    .contentType(ApiResponses.JSON_UTF8)
                    .bodyValue(ApiResponse.of(code, messages.get(code, locale)));
        });
    }
}