package cn.edu.xmu.javaee.productdemo.common;

public class BusinessException extends RuntimeException {

    private final ReturnNo returnNo;

    public BusinessException(ReturnNo returnNo, String message) {
        super(message);
        this.returnNo = returnNo;
    }

    public ReturnNo getReturnNo() {
        return returnNo;
    }
}