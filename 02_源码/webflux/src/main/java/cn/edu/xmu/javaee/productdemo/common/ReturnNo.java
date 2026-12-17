package cn.edu.xmu.javaee.productdemo.common;

import org.springframework.http.HttpStatus;

public enum ReturnNo {
    OK(0, HttpStatus.OK),
    CREATED(1, HttpStatus.CREATED),
    INTERNAL_SERVER_ERR(2, HttpStatus.INTERNAL_SERVER_ERROR),
    FIELD_NOTVALID(3, HttpStatus.BAD_REQUEST),
    RESOURCE_ID_NOTEXIST(4, HttpStatus.NOT_FOUND),
    AUTH_INVALID_JWT(5, HttpStatus.UNAUTHORIZED),
    AUTH_JWT_EXPIRED(6, HttpStatus.UNAUTHORIZED),
    STATENOTALLOW(7, HttpStatus.FORBIDDEN),
    IMG_FORMAT_ERROR(8, HttpStatus.BAD_REQUEST),
    IMG_SIZE_EXCEED(9, HttpStatus.BAD_REQUEST),
    PARAMETER_MISSED(10, HttpStatus.BAD_REQUEST),
    RESOURCE_FALSIFY(11, HttpStatus.BAD_REQUEST),
    AUTH_INVALID_ACCOUNT(12, HttpStatus.UNAUTHORIZED),
    AUTH_ID_NOTEXIST(13, HttpStatus.UNAUTHORIZED),
    AUTH_USER_FORBIDDEN(14, HttpStatus.FORBIDDEN),
    AUTH_NEED_LOGIN(15, HttpStatus.UNAUTHORIZED),
    AUTH_NO_RIGHT(16, HttpStatus.FORBIDDEN),
    RESOURCE_ID_OUTSCOPE(17, HttpStatus.FORBIDDEN),
    SERVICE_TIMEOUT(18, HttpStatus.GATEWAY_TIMEOUT),
    APPLICATION_PARAM_ERR(20, HttpStatus.INTERNAL_SERVER_ERROR),
    INCONSISTENT_DATA(21, HttpStatus.CONFLICT);

    private final int errno;
    private final HttpStatus status;

    ReturnNo(int errno, HttpStatus status) {
        this.errno = errno;
        this.status = status;
    }

    public int errno() {
        return errno;
    }

    public HttpStatus status() {
        return status;
    }
}