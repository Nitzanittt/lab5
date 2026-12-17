package cn.edu.xmu.javaee.productdemo.common;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

public final class ApiResponses {

    public static final MediaType JSON_UTF8 = MediaType.parseMediaType("application/json;charset=UTF-8");

    private ApiResponses() {
    }

    public static ResponseEntity<ApiResponse> of(HttpStatus status, ReturnNo code, String message, Object data) {
        return ResponseEntity.status(status)
                .contentType(JSON_UTF8)
                .body(ApiResponse.of(code, message, data));
    }

    public static ResponseEntity<ApiResponse> of(ReturnNo code, String message, Object data) {
        return of(code.status(), code, message, data);
    }
}