package cn.edu.xmu.javaee.productdemo.repository.entity;

import org.springframework.data.annotation.Id;
import org.springframework.data.relational.core.mapping.Column;
import org.springframework.data.relational.core.mapping.Table;

import java.time.LocalDateTime;

@Table("goods_goods")
public record GoodsRelationEntity(
        @Id Long id,
        @Column("product_id") Long productId,
        @Column("relate_product_id") Long relateProductId,
        String creator,
        @Column("gmt_create") LocalDateTime gmtCreate,
        String modifier,
        @Column("gmt_modified") LocalDateTime gmtModified
) {
}