-- ============================================================================
-- 实验五：商品三表结构说明（仅作文档，不参与任何启动流程）
-- ============================================================================
-- 重要：本文件不会被应用执行。
--   spring.sql.init.mode = never，应用只读取已经由实验三原始 product.sql
--   建好的数据库；不得用本文件去建表，也不得靠 Hibernate 的 ddl-auto 生成表。
--
-- 来源：mysql-read-write-lab3-main/source/5. SpringAOP/conf/mysql/sql/product.sql
--   product.sql 字节数 2,103,953
--   SHA-256 3c88c178e7b1c4b78401be10dd02bc2cf31ec7e852a7fac904538c2861dbe438
--
-- 本文件与原始 DDL 逐字对齐，包含原始的两处二级索引与外键；
-- 曾出现过的 bigint / datetime / sku_sn / 缺索引版本一律作废。
-- ============================================================================

CREATE TABLE IF NOT EXISTS `goods_goods` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `product_id` int unsigned NOT NULL,
  `relate_product_id` int unsigned NOT NULL,
  `creator` varchar(128) DEFAULT NULL,
  `gmt_create` timestamp NULL DEFAULT NULL,
  `modifier` varchar(128) DEFAULT NULL,
  `gmt_modified` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `goods_goods_goods_product_id_fk` (`product_id`),
  KEY `goods_goods_goods_product_id_fk_2` (`relate_product_id`),
  CONSTRAINT `goods_goods_goods_product_id_fk` FOREIGN KEY (`product_id`) REFERENCES `goods_product` (`id`),
  CONSTRAINT `goods_goods_goods_product_id_fk_2` FOREIGN KEY (`relate_product_id`) REFERENCES `goods_product` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='商品集合';

CREATE TABLE IF NOT EXISTS `goods_product` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `shop_id` int unsigned DEFAULT NULL,
  `category_id` int unsigned DEFAULT '0',
  `template_id` int unsigned DEFAULT '0',
  `name` varchar(128) DEFAULT NULL,
  `original_price` int unsigned DEFAULT NULL,
  `weight` int unsigned DEFAULT '1',
  `barcode` varchar(128) DEFAULT NULL,
  `unit` varchar(64) DEFAULT '个',
  `origin_place` varchar(128) DEFAULT NULL COMMENT '产地',
  `creator` varchar(128) DEFAULT NULL,
  `modifier` varchar(128) DEFAULT NULL,
  `gmt_create` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `gmt_modified` timestamp NULL DEFAULT NULL,
  `status` tinyint DEFAULT '0',
  `commission_ratio` int DEFAULT NULL,
  `shop_logistic_id` int unsigned DEFAULT NULL,
  `free_threshold` int unsigned NOT NULL DEFAULT '0' COMMENT '免邮门槛',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='商品';

CREATE TABLE IF NOT EXISTS `goods_onsale` (
  `id` int unsigned NOT NULL AUTO_INCREMENT,
  `shop_id` int unsigned DEFAULT NULL,
  `product_id` int unsigned DEFAULT NULL,
  `price` int unsigned DEFAULT NULL,
  `begin_time` timestamp NULL DEFAULT NULL,
  `end_time` timestamp NULL DEFAULT NULL,
  `quantity` int DEFAULT NULL,
  `type` tinyint DEFAULT NULL,
  `creator` varchar(128) DEFAULT NULL,
  `modifier` varchar(128) DEFAULT NULL,
  `gmt_create` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `gmt_modified` timestamp NULL DEFAULT NULL,
  `max_quantity` int DEFAULT '50',
  `invalid` tinyint NOT NULL DEFAULT '1',
  PRIMARY KEY (`id`),
  KEY `goods_onsale_goods_product_id_fk` (`product_id`),
  CONSTRAINT `goods_onsale_goods_product_id_fk` FOREIGN KEY (`product_id`) REFERENCES `goods_product` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='价格与数量';
