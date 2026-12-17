package cn.edu.xmu.javaee.productdemo.repository;

import cn.edu.xmu.javaee.productdemo.repository.entity.ProductEntity;
import org.springframework.data.r2dbc.repository.Query;
import org.springframework.data.r2dbc.repository.R2dbcRepository;
import org.springframework.data.repository.query.Param;
import reactor.core.publisher.Flux;

import java.util.Collection;

public interface ProductRepository extends R2dbcRepository<ProductEntity, Long> {

    @Query("""
            SELECT * FROM goods_product
            WHERE name LIKE CONCAT('%', :name, '%')
            ORDER BY id
            LIMIT 100
            """)
    Flux<ProductEntity> searchByName(@Param("name") String name);

    @Query("""
            SELECT * FROM goods_product
            WHERE shop_id = :shopId AND name LIKE CONCAT('%', :name, '%')
            ORDER BY id
            LIMIT 100
            """)
    Flux<ProductEntity> searchByShopIdAndName(@Param("shopId") Long shopId, @Param("name") String name);

    @Query("""
            SELECT * FROM goods_product
            WHERE id IN (:ids)
            ORDER BY id
            """)
    Flux<ProductEntity> findByIdInOrderByIdAsc(@Param("ids") Collection<Long> ids);
}