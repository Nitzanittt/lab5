package cn.edu.xmu.javaee.productdemo.service.vo;

import cn.edu.xmu.clonefactory.CopyFrom;
import cn.edu.xmu.javaee.productdemo.repository.entity.OnSaleEntity;

import java.time.LocalDateTime;

@CopyFrom(OnSaleEntity.class)
public record OnSaleVo(
        Long id,
        Long price,
        LocalDateTime beginTime,
        LocalDateTime endTime,
        Integer quantity,
        Integer maxQuantity,
        String skuSn,
        String creator,
        String modifier,
        LocalDateTime gmtCreate,
        LocalDateTime gmtModified
) {

    public static OnSaleVo empty() {
        return new OnSaleVo(null, null, null, null, null, null,
                null, null, null, null, null);
    }
}