# Spring Data R2DBC 开发指南

本文补充课件中的 Spring Data R2DBC 章节，对应当前项目代码。

## 1. 定位

Spring Data R2DBC 是响应式关系数据库访问抽象，不是 JPA：

- 没有 Session / Persistence Context
- 没有实体关系懒加载
- 没有一级缓存和脏检查
- Repository 方法返回 `Mono` 或 `Flux`
- 数据库操作在订阅后执行

## 2. 依赖

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-data-r2dbc</artifactId>
</dependency>
<dependency>
    <groupId>io.asyncer</groupId>
    <artifactId>r2dbc-mysql</artifactId>
    <scope>runtime</scope>
</dependency>
```

## 3. 实体映射

```java
@Table("goods_product")
public record ProductEntity(
        @Id Long id,
        @Column("shop_id") Long shopId,
        String name,
        @Column("original_price") Long originalPrice
) {
}
```

要点：

- `@Table` 指定表名
- `@Id` 标记主键
- `@Column` 显式映射 snake_case 列名
- 可以使用不可变 record
- 一个实体只映射当前查询行的字段

## 4. 三种访问方式

### 4.1 Repository CRUD

```java
public interface ProductRepository
        extends R2dbcRepository<ProductEntity, Long> {
}
```

适合：

- `findById`
- `save`
- `deleteById`
- 简单派生查询

### 4.2 显式 `@Query`

```java
@Query("""
        SELECT * FROM goods_product
        WHERE name = :name
        ORDER BY id
        LIMIT 100
        """)
Flux<ProductEntity> searchByName(@Param("name") String name);
```

修改语句需要使用 `@Modifying`：

```java
@Modifying
@Query("DELETE FROM goods_onsale WHERE product_id = :productId")
Mono<Void> deleteAllByProductId(@Param("productId") Long productId);
```

### 4.3 `DatabaseClient`

适合动态条件、多表联接和自定义投影：

```java
return databaseClient.sql("""
        SELECT p.id, p.name, s.price
        FROM goods_product p
        JOIN goods_onsale s ON s.product_id = p.id
        WHERE p.id = :id
        """)
        .bind("id", productId)
        .map((row, metadata) -> new ProductPriceView(
                row.get("id", Long.class),
                row.get("name", String.class),
                row.get("price", Long.class)))
        .one();
```

## 5. 响应式事务

```java
@Transactional
public Mono<Void> deleteProduct(Long id) {
    return onSaleRepository.deleteAllByProductId(id)
            .then(goodsRelationRepository.deleteAllByProductId(id))
            .then(productRepository.deleteById(id));
}
```

事务生命周期：

- 订阅时开启事务
- `onComplete` 时提交
- `onError` 时回滚
- `cancel` 时清理资源

注意：

- `@Transactional` 方法必须返回 Publisher
- 调用方必须订阅返回的 Publisher
- 自调用会导致事务注解失效
- 不要在事务中调用 `block()`
- 不要把事务链路拆成多个独立 `subscribe()`

函数式事务可以使用：

```java
return transactionalOperator.transactional(service.deleteProduct(id));
```

## 6. 配置

```yaml
spring:
  r2dbc:
    url: r2dbc:mysql://localhost:3306/oomall_demo?serverZoneId=Asia/Shanghai
    username: demouser
    password: ${DB_PASSWORD}   # 口令由环境变量注入，不写入仓库
    pool:
      enabled: true
      initial-size: 3
      max-size: 30
  codec:
    max-in-memory-size: 2MB
```

R2DBC 不能使用 JDBC URL、`DataSource`、Druid 或 JPA 代替。

## 7. 测试

单元测试：

```java
when(repository.findById(1L)).thenReturn(Mono.just(product));

StepVerifier.create(service.get(1L))
        .assertNext(result -> assertEquals("product", result.name()))
        .verifyComplete();
```

Repository 集成测试建议使用 Testcontainers MySQL，接口测试使用 `WebTestClient`。

## 8. 常见陷阱

- 把 R2DBC 当 JPA 使用
- 依赖实体关系懒加载
- 无界 `findAll()` 或大结果集 `collectList()`
- 复杂联接导致 N+1 查询
- 在事件循环线程中执行阻塞 JDBC
- 事务方法返回 Publisher 但没有真正订阅
- 只做 mock 测试，没有真实数据库验证

## 9. 本项目对应代码

- `ProductRepository`
- `OnSaleRepository`
- `GoodsRelationRepository`
- `ProductService`
- `ProductServiceTest`
- `ProductControllersTest`