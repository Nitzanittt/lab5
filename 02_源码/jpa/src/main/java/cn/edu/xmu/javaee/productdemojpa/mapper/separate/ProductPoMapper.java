package cn.edu.xmu.javaee.productdemojpa.mapper.separate;

import cn.edu.xmu.javaee.productdemojpa.mapper.separate.po.ProductPo;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;

public interface ProductPoMapper extends JpaRepository<ProductPo, Long> {
    List<ProductPo> findByName(String name, Pageable pageable);
    List<ProductPo> findByShopIdAndName(Long shopId, String name, Pageable pageable);
    List<ProductPo> findByIdInOrderByIdAsc(List<Long> ids);
}
