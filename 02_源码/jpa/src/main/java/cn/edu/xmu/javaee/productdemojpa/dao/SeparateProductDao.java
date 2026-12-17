package cn.edu.xmu.javaee.productdemojpa.dao;

import cn.edu.xmu.javaee.core.bean.RequestVariables;
import cn.edu.xmu.javaee.core.exception.BusinessException;
import cn.edu.xmu.javaee.core.model.ReturnNo;
import cn.edu.xmu.javaee.core.util.JacksonUtil;
import cn.edu.xmu.javaee.productdemojpa.dao.bo.OnSale;
import cn.edu.xmu.javaee.productdemojpa.dao.bo.Product;
import cn.edu.xmu.javaee.productdemojpa.mapper.separate.GoodsPoMapper;
import cn.edu.xmu.javaee.productdemojpa.mapper.separate.ProductPoMapper;
import cn.edu.xmu.javaee.productdemojpa.mapper.separate.po.GoodsPo;
import cn.edu.xmu.javaee.productdemojpa.mapper.separate.po.ProductPo;
import cn.edu.xmu.javaee.productdemojpa.util.CloneFactory;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.context.MessageSource;
import org.springframework.dao.DataAccessException;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Repository;

import java.util.*;
import java.util.stream.Collectors;

import static cn.edu.xmu.javaee.core.model.Constants.PLATFORM;

@Slf4j
@RequiredArgsConstructor
@Repository("separate")
public class SeparateProductDao implements FindProduct {

    private final RequestVariables requestVariables;
    private final MessageSource messageSource;
    private final ProductPoMapper productPoMapper;
    private final OnSaleDao onSaleDao;
    private final GoodsPoMapper goodsPoMapper;

    /**
     * 分开的Entity对象
     * @param shopId 商铺id
     * @param productId 产品id
     * @return
     * @throws BusinessException
     */
    @Override
    public Product findById(Long shopId, Long productId) throws BusinessException {
        Product product = null;
        Locale locale = this.requestVariables.getLocale();
        try {
            Optional<ProductPo> ret = this.productPoMapper.findById(productId);
            ProductPo productPo =  ret.orElseThrow(()->
                    new BusinessException(ReturnNo.RESOURCE_ID_NOTEXIST, JacksonUtil.toJson(new String[] {messageSource.getMessage("product", null, locale), productId.toString()})));
            if (!Objects.equals(shopId, productPo.getShopId()) && !PLATFORM.equals(shopId)) {
                String[] objects = new String[]{messageSource.getMessage("product", null, locale), productId.toString(), shopId.toString()};
                throw new BusinessException(ReturnNo.RESOURCE_ID_OUTSCOPE, JacksonUtil.toJson(objects));
            }
            product = this.getFullProduct(productPo);
            log.debug("findById: product = {}", product);
        } catch (DataAccessException e) {
            log.error(e.getMessage());
            throw new BusinessException(ReturnNo.INTERNAL_SERVER_ERR, e.getMessage());
        }
        return product;
    }

    /**
     * 用孤立对象实现关联的Product对象
     * @param shopId 商铺id 为PLATFROM则在全系统寻找，否则在商铺内寻找
     * @param name 名称
     * @return Product对象列表，带关联的Product返回
     */
    public List<Product> retrieveByName(Long shopId, String name) throws BusinessException {
        List<Product> productList = new ArrayList<>();
        try {
            Pageable pageable = PageRequest.of(0, 100);
            List<ProductPo> productPoList;
            if (PLATFORM.equals(shopId)) {
                productPoList = this.productPoMapper.findByName(name, pageable);
            }else{
                productPoList = this.productPoMapper.findByShopIdAndName(shopId, name, pageable);
            }
            for (ProductPo po : productPoList) {
                Product product = this.getFullProduct(po);
                productList.add(product);
            }
            log.debug("retrieveByName: productList = {}", productList);
        } catch (DataAccessException e) {
            log.error(e.getMessage());
            throw new BusinessException(ReturnNo.INTERNAL_SERVER_ERR, e.getMessage());
        }

        return productList;
    }

    /**
     * 获得关联的对象
     * @param productPo product po对象
     * @return 关联的Product对象
     * @throws DataAccessException
     */
    private Product getFullProduct(ProductPo productPo) throws DataAccessException {
        assert productPo != null;
        Product product = CloneFactory.copy(new Product(), productPo);
        log.debug("getFullProduct: product = {}",product);
        List<OnSale> latestOnSale = this.onSaleDao.getLatestOnSale(productPo.getId());
        product.setOnSaleList(latestOnSale);

        List<Product> otherProduct = this.retrieveOtherProduct(productPo);
        product.setOtherProduct(otherProduct);
        log.debug("getFullProduct: fullproduct = {}",product);
        return product;
    }

    /**
     * 获得相关的产品对象
     *
     * <p>关联关系的读取顺序、去重与空集合处理与 WebFlux 版本严格对齐：</p>
     * <ul>
     *   <li>goods_goods 按 id 升序读取，与 {@code ORDER BY id} 一致；</li>
     *   <li>关联商品 id 去重后再按 id 升序取商品；</li>
     *   <li>关系表为空时不执行第 ④ 条查询，两版本都不发这条空 IN 查询。</li>
     * </ul>
     *
     * @param productPo product po对象
     * @return 相关产品对象列表
     * @throws DataAccessException
     */
    private List<Product> retrieveOtherProduct(ProductPo productPo) throws DataAccessException {
        assert productPo != null;
        List<GoodsPo> goodsPos = this.goodsPoMapper.findByProductIdOrderByIdAsc(productPo.getId());
        List<Long> productIds = goodsPos.stream()
                .map(GoodsPo::getRelateProductId)
                .filter(Objects::nonNull)
                .distinct()
                .collect(Collectors.toList());
        if (productIds.isEmpty()) {
            return List.of();
        }
        List<ProductPo> productPoList = this.productPoMapper.findByIdInOrderByIdAsc(productIds);
        return productPoList.stream().map(po -> CloneFactory.copy(new Product(), po)).collect(Collectors.toList());
    }
}
