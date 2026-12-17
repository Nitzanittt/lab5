package cn.edu.xmu.javaee.productdemojpa.controller;

import cn.edu.xmu.javaee.core.model.ReturnNo;
import cn.edu.xmu.javaee.core.model.ReturnObject;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

import static cn.edu.xmu.javaee.productdemojpa.util.Common.changeHttpStatus;

/**
 * 路径参数类型不合法等框架级异常，按统一信封返回，
 * 与响应式版本的 PARAMETER_MISSED(10) 保持一致。
 */
@RestControllerAdvice
public class ApiExceptionAdvice {

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    public ReturnObject handleTypeMismatch(MethodArgumentTypeMismatchException ex, HttpServletResponse response) {
        ReturnObject retObj = new ReturnObject(ReturnNo.PARAMETER_MISSED, "Required parameter is missing");
        changeHttpStatus(retObj.getCode(), response);
        return retObj;
    }
}
