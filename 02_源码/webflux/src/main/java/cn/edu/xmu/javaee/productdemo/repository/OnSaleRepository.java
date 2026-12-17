package cn.edu.xmu.javaee.productdemo.repository;

import cn.edu.xmu.javaee.productdemo.repository.entity.OnSaleEntity;
import org.springframework.data.r2dbc.repository.Modifying;
import org.springframework.data.r2dbc.repository.Query;
import org.springframework.data.r2dbc.repository.R2dbcRepository;
import org.springframework.data.repository.query.Param;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

import java.time.LocalDateTime;

public interface OnSaleRepository extends R2dbcRepository<OnSaleEntity, Long> {

    /**
     * 取当前有效的在售记录。
     *
     * <p>有效期条件必须与实验三 JPA 基线完全一致：{@code begin_time < now AND end_time > now}。
     * 旧实现写成 {@code begin_time <= now}，当记录的 begin_time 恰好等于本次请求的 now 时，
     * 两个版本会返回不同结果，属于被测语义不一致而不是实现差异。</p>
     */
    @Query("""
            SELECT * FROM goods_onsale
            WHERE product_id = :productId
              AND begin_time < :now
              AND end_time > :now
            ORDER BY end_time DESC
            LIMIT 100
            """)
    Flux<OnSaleEntity> findActiveByProductId(@Param("productId") Long productId,
                                             @Param("now") LocalDateTime now);

    @Modifying
    @Query("DELETE FROM goods_onsale WHERE product_id = :productId")
    Mono<Void> deleteAllByProductId(@Param("productId") Long productId);
}