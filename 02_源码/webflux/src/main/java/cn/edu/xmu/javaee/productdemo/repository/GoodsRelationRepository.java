package cn.edu.xmu.javaee.productdemo.repository;

import cn.edu.xmu.javaee.productdemo.repository.entity.GoodsRelationEntity;
import org.springframework.data.r2dbc.repository.Modifying;
import org.springframework.data.r2dbc.repository.Query;
import org.springframework.data.r2dbc.repository.R2dbcRepository;
import org.springframework.data.repository.query.Param;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

public interface GoodsRelationRepository extends R2dbcRepository<GoodsRelationEntity, Long> {

    Flux<GoodsRelationEntity> findByProductIdOrderByIdAsc(Long productId);

    @Modifying
    @Query("DELETE FROM goods_goods WHERE product_id = :productId OR relate_product_id = :productId")
    Mono<Void> deleteAllByProductId(@Param("productId") Long productId);
}