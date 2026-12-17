package cn.edu.xmu.javaee.productdemo.service.domain;

import java.time.LocalDateTime;

/**
 * 商品更新时的审计字段变更。
 */
public record ProductAuditChange(
        String modifier,
        LocalDateTime gmtModified
) {
}