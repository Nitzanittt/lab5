package cn.edu.xmu.javaee.productdemo.service.vo;

import cn.edu.xmu.clonefactory.CopyFrom;
import cn.edu.xmu.javaee.productdemo.repository.entity.ProductEntity;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 管理端商品视图，字段来自商品实体。
 */
@CopyFrom(ProductEntity.class)
public record ProductVo(
        Long id,
        Long shopId,
        String skuSn,
        String name,
        Long originalPrice,
        Long weight,
        String barcode,
        String unit,
        String originPlace,
        List<CustomerProductVo> otherProduct,
        List<OnSaleVo> onsaleList,
        String creator,
        String modifier,
        LocalDateTime gmtCreate,
        LocalDateTime gmtModified
) {

    /**
     * CloneFactory 的 record 目标模板。
     */
    public static ProductVo empty() {
        return new ProductVo(null, null, null, null, null, null,
                null, null, null, null, null, null, null, null, null);
    }
}