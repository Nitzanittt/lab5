package cn.edu.xmu.javaee.productdemo.service;

import cn.edu.xmu.clonefactory.util.CloneFactory;
import cn.edu.xmu.javaee.productdemo.common.BusinessException;
import cn.edu.xmu.javaee.productdemo.common.ReturnNo;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductAuditChange;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductCommand;
import cn.edu.xmu.javaee.productdemo.repository.GoodsRelationRepository;
import cn.edu.xmu.javaee.productdemo.repository.OnSaleRepository;
import cn.edu.xmu.javaee.productdemo.repository.ProductRepository;
import cn.edu.xmu.javaee.productdemo.repository.entity.GoodsRelationEntity;
import cn.edu.xmu.javaee.productdemo.repository.entity.OnSaleEntity;
import cn.edu.xmu.javaee.productdemo.repository.entity.ProductEntity;
import cn.edu.xmu.javaee.productdemo.service.vo.CustomerProductVo;
import cn.edu.xmu.javaee.productdemo.service.vo.ProductVo;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

import java.time.Duration;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

@Slf4j
@Service
@RequiredArgsConstructor
public class ProductService {
    private static final long PLATFORM_SHOP_ID = 0L;
    private static final Duration QUERY_TIMEOUT = Duration.ofSeconds(3);

    private final ProductRepository productRepository;
    private final OnSaleRepository onSaleRepository;
    private final GoodsRelationRepository goodsRelationRepository;

    /**
     * 商品详情需要同时读取活动价格和关联商品，使用只读事务保证多次查询处于同一事务上下文。
     */
    @Transactional(readOnly = true)
    public Mono<CustomerProductVo> retrieveCustomerProduct(Long id) {
        return productRepository.findById(id)
                .switchIfEmpty(Mono.error(productNotFound(id)))
                .flatMap(this::enrichCustomerProduct)
                .timeout(QUERY_TIMEOUT)
                .doOnSubscribe(subscription -> log.debug("subscribe customer-product id={}", id))
                .doOnNext(product -> log.debug("loaded customer-product id={}", product.id()))
                .doFinally(signal -> log.debug("customer-product id={} finished with {}", id, signal));
    }

    /**
     * 搜索结果会对每个商品继续查询价格和关联商品，使用只读事务保证整条读取链路一致。
     */
    @Transactional(readOnly = true)
    public Flux<CustomerProductVo> retrieveCustomerProductsByName(String name) {
        return productRepository.searchByName(name)
                .concatMap(this::enrichCustomerProduct)
                .timeout(QUERY_TIMEOUT)
                .doOnSubscribe(subscription -> log.debug("subscribe customer-product search name={}", name))
                .doOnNext(product -> log.debug("stream customer-product id={}", product.id()))
                .doFinally(signal -> log.debug("customer-product search name={} finished with {}", name, signal));
    }

    /**
     * 管理员查询商品信息：沿用实验三管理员查询的商品归属校验，并保留在售记录与关联商品的查询。
     *
     * <p>正式被测路径上不再挂 {@code timeout(3s)}：JPA 基线没有等价的端到端超时，
     * 若只在 WebFlux 侧设置，200 并发档尾部超过 3 秒的请求会被判成 504，
     * 两个版本的错误率就不再可比。超时控制统一交给 JMeter 的响应超时参数。</p>
     */
    @Transactional(readOnly = true)
    public Mono<CustomerProductVo> retrieveAdminProduct(Long shopId, Long id) {
        return findProductInScope(shopId, id)
                .flatMap(this::enrichCustomerProduct);
    }

    @Transactional(readOnly = true)
    public Mono<ProductVo> retrieveProduct(Long shopId, Long id) {
        return findProductInScope(shopId, id)
                .map(this::toProductVo)
                .timeout(QUERY_TIMEOUT);
    }

    @Transactional(readOnly = true)
    public Flux<ProductVo> retrieveProductsByName(Long shopId, String name) {
        Flux<ProductEntity> products = Objects.equals(shopId, PLATFORM_SHOP_ID)
                ? productRepository.searchByName(name)
                : productRepository.searchByShopIdAndName(shopId, name);
        return products.map(this::toProductVo).timeout(QUERY_TIMEOUT);
    }

    @Transactional
    public Mono<ProductVo> createProduct(Long shopId, ProductCommand command, String operator) {
        ProductEntity product = CloneFactory.copyNotNull(ProductEntity.draft(shopId, operator), command);
        return productRepository.save(product).map(this::toProductVo);
    }

    @Transactional
    public Mono<Void> modifyProduct(Long shopId, Long id, ProductCommand command, String operator) {
        return findProductInScope(shopId, id)
                .flatMap(original -> {
                    ProductEntity changed = CloneFactory.copyNotNull(original, command);
                    changed = CloneFactory.copyNotNull(changed,
                            new ProductAuditChange(operator, LocalDateTime.now()));
                    return productRepository.save(changed).then();
                });
    }

    @Transactional
    public Mono<Void> deleteProduct(Long shopId, Long id) {
        return findProductInScope(shopId, id)
                .flatMap(product -> onSaleRepository.deleteAllByProductId(id)
                        .then(goodsRelationRepository.deleteAllByProductId(id))
                        .then(productRepository.deleteById(id)));
    }

    /**
     * 按实验三的执行顺序补齐在售记录与关联商品：商品 → 在售 → 关联关系 → 关联商品。
     *
     * <p>旧实现用 {@code Mono.zip(activeSale, otherProducts)} 并发订阅两条链路，
     * 在同一事务连接上并发执行，SQL 的实际顺序不确定，与 JPA 的顺序读取不可直接对照。
     * 改为串行 flatMap 后，两版本的业务 SQL 条数、顺序与语义完全对应；
     * 响应式仍然不占用等待线程，只是放弃了对同一连接的并发争用。</p>
     */
    private Mono<CustomerProductVo> enrichCustomerProduct(ProductEntity product) {
        LocalDateTime now = LocalDateTime.now();
        return onSaleRepository.findActiveByProductId(product.id(), now)
                .next()
                .map(Optional::of)
                .defaultIfEmpty(Optional.empty())
                .flatMap(sale -> loadRelatedProducts(product.id())
                        .collectList()
                        .map(otherProducts -> toCustomerProductVo(product, sale.orElse(null), otherProducts)));
    }

    private Flux<CustomerProductVo> loadRelatedProducts(Long productId) {
        return goodsRelationRepository.findByProductIdOrderByIdAsc(productId)
                .map(GoodsRelationEntity::relateProductId)
                .filter(Objects::nonNull)
                .distinct()
                .collectList()
                .flatMapMany(ids -> ids.isEmpty()
                        ? Flux.empty()
                        : productRepository.findByIdInOrderByIdAsc(ids))
                .map(product -> toCustomerProductVo(product, null, null));
    }

    private CustomerProductVo toCustomerProductVo(ProductEntity product,
                                                    OnSaleEntity activeSale,
                                                    List<CustomerProductVo> otherProducts) {
        CustomerProductVo vo = CloneFactory.copy(CustomerProductVo.empty(otherProducts), product);
        if (activeSale != null) {
            vo = CloneFactory.copy(vo, activeSale);
        }
        return vo;
    }

    private ProductVo toProductVo(ProductEntity product) {
        return CloneFactory.copy(ProductVo.empty(), product);
    }

    private Mono<ProductEntity> findProductInScope(Long shopId, Long productId) {
        return productRepository.findById(productId)
                .switchIfEmpty(Mono.error(productNotFound(productId)))
                .flatMap(product -> {
                    if (Objects.equals(shopId, PLATFORM_SHOP_ID) || Objects.equals(shopId, product.shopId())) {
                        return Mono.just(product);
                    }
                    return Mono.error(new BusinessException(
                            ReturnNo.RESOURCE_ID_OUTSCOPE,
                            "Product object (id=" + productId + ") exceeds the range of shopid = " + shopId
                    ));
                });
    }

    private BusinessException productNotFound(Long productId) {
        return new BusinessException(
                ReturnNo.RESOURCE_ID_NOTEXIST,
                "Product object (id=" + productId + ") is not exist"
        );
    }
}