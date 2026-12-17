package cn.edu.xmu.javaee.productdemo.common;

import com.fasterxml.jackson.annotation.JsonPropertyOrder;

/**
 * 响应信封。键顺序与 MVC 版本保持一致，便于逐字节比对。
 */
@JsonPropertyOrder({"data", "errmsg", "errno"})
public record ApiResponse(int errno, String errmsg, Object data) {

    public static ApiResponse of(ReturnNo code, String message) {
        return new ApiResponse(code.errno(), message, null);
    }

    public static ApiResponse of(ReturnNo code, String message, Object data) {
        return new ApiResponse(code.errno(), message, data);
    }
}
