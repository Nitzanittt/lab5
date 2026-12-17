package cn.edu.xmu.javaee.productdemo.service.domain;

/**
 * 商品创建或修改的领域命令对象。
 *
 * <p>该对象属于 Service 层输入模型，不是 HTTP 请求 DTO。</p>
 */
public record ProductCommand(
        String name,
        Long originalPrice,
        Long weight,
        String barcode,
        String unit,
        String originPlace
) {

    /**
     * 为 CloneFactory 提供目标模板，未匹配字段保持 null。
     */
    public static ProductCommand empty() {
        return new ProductCommand(null, null, null, null, null, null);
    }
}