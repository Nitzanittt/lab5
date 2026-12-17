package cn.edu.xmu.javaee.productdemo.service.vo;

import cn.edu.xmu.clonefactory.CopyFrom;
import cn.edu.xmu.javaee.productdemo.repository.entity.OnSaleEntity;
import cn.edu.xmu.javaee.productdemo.repository.entity.ProductEntity;

import java.util.List;

/**
 * 消费者商品视图，组合商品实体与活动价格实体。
 */
@CopyFrom({ProductEntity.class, OnSaleEntity.class})
public record CustomerProductVo(
        @CopyFrom.Exclude({OnSaleEntity.class}) Long id,
        Long shopId,
        String skuSn,
        String name,
        Long originalPrice,
        Long weight,
        Long price,
        String barcode,
        String unit,
        String originPlace,
        Integer quantity,
        Integer maxQuantity,
        List<CustomerProductVo> otherProduct
) {

    /**
     * CloneFactory 的 record 目标模板。
     */
    public static CustomerProductVo empty(List<CustomerProductVo> otherProduct) {
        return new CustomerProductVo(null, null, null, null, null, null,
                null, null, null, null, null, null, otherProduct);
    }
}