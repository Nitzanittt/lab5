package cn.edu.xmu.javaee.productdemo.common;

import cn.edu.xmu.javaee.productdemo.config.RequestLocaleResolver;
import jakarta.validation.ConstraintViolationException;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.FieldError;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.bind.support.WebExchangeBindException;
import org.springframework.web.server.ServerWebExchange;
import org.springframework.web.server.ServerWebInputException;

import java.util.Locale;
import java.util.concurrent.TimeoutException;

@Slf4j
@RestControllerAdvice
public class GlobalExceptionHandler {

    private final ApiMessages messages;
    private final RequestLocaleResolver localeResolver;

    public GlobalExceptionHandler(ApiMessages messages, RequestLocaleResolver localeResolver) {
        this.messages = messages;
        this.localeResolver = localeResolver;
    }

    @ExceptionHandler(BusinessException.class)
    public ResponseEntity<ApiResponse> handleBusiness(BusinessException exception,
                                                       ServerWebExchange exchange) {
        ReturnNo code = exception.getReturnNo();
        Locale locale = localeResolver.resolve(exchange);
        return ApiResponses.of(code.status(), code, canonical(code, locale), null);
    }

    /**
     * 与 MVC 版本对齐的固定消息，避免 i18n 模板差异导致响应体不一致。
     */
    private String canonical(ReturnNo code, Locale locale) {
        return switch (code) {
            case AUTH_NEED_LOGIN -> "Need login";
            case RESOURCE_ID_NOTEXIST -> "Resource does not exist";
            case RESOURCE_ID_OUTSCOPE -> "Resource exceeds the permitted shop scope";
            default -> messages.get(code, locale);
        };
    }

    @ExceptionHandler(WebExchangeBindException.class)
    public ResponseEntity<ApiResponse> handleBinding(WebExchangeBindException exception,
                                                       ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        String message = exception.getFieldErrors().stream()
                .map(FieldError::getDefaultMessage)
                .filter(value -> value != null && !value.isBlank())
                .findFirst()
                .orElse(messages.get(ReturnNo.FIELD_NOTVALID, locale));
        return ApiResponses.of(HttpStatus.BAD_REQUEST, ReturnNo.FIELD_NOTVALID, message, null);
    }

    @ExceptionHandler(ServerWebInputException.class)
    public ResponseEntity<ApiResponse> handleInput(ServerWebInputException exception,
                                                    ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        String message = "Required parameter is missing";
        return ApiResponses.of(HttpStatus.BAD_REQUEST, ReturnNo.PARAMETER_MISSED, message, null);
    }

    @ExceptionHandler(ConstraintViolationException.class)
    public ResponseEntity<ApiResponse> handleConstraint(ConstraintViolationException exception,
                                                         ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        String message = exception.getConstraintViolations().stream()
                .findFirst()
                .map(violation -> violation.getMessage())
                .orElse(messages.get(ReturnNo.FIELD_NOTVALID, locale));
        return ApiResponses.of(HttpStatus.BAD_REQUEST, ReturnNo.FIELD_NOTVALID, message, null);
    }

    @ExceptionHandler(TimeoutException.class)
    public ResponseEntity<ApiResponse> handleTimeout(TimeoutException exception,
                                                      ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        log.warn("Reactive request timed out", exception);
        return ApiResponses.of(HttpStatus.GATEWAY_TIMEOUT, ReturnNo.SERVICE_TIMEOUT,
                messages.get(ReturnNo.SERVICE_TIMEOUT, locale), null);
    }

    @ExceptionHandler(DataIntegrityViolationException.class)
    public ResponseEntity<ApiResponse> handleDataIntegrity(DataIntegrityViolationException exception,
                                                            ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        return ApiResponses.of(HttpStatus.BAD_REQUEST, ReturnNo.FIELD_NOTVALID,
                messages.get(ReturnNo.FIELD_NOTVALID, locale), null);
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<ApiResponse> handleUnexpected(Exception exception,
                                                         ServerWebExchange exchange) {
        Locale locale = localeResolver.resolve(exchange);
        log.error("Unhandled request error", exception);
        return ApiResponses.of(HttpStatus.INTERNAL_SERVER_ERROR, ReturnNo.INTERNAL_SERVER_ERR,
                messages.get(ReturnNo.INTERNAL_SERVER_ERR, locale), null);
    }
}