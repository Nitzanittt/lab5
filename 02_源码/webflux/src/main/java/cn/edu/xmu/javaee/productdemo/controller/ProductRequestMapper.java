package cn.edu.xmu.javaee.productdemo.controller;

import cn.edu.xmu.clonefactory.util.CloneFactory;
import cn.edu.xmu.javaee.productdemo.controller.dto.ProductRequest;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductCommand;

/**
 * Web 层请求 DTO 到 Service 命令对象的转换器。
 */
public final class ProductRequestMapper {

    private ProductRequestMapper() {
    }

    public static ProductCommand toCommand(ProductRequest request) {
        return CloneFactory.copy(ProductCommand.empty(), request);
    }
}