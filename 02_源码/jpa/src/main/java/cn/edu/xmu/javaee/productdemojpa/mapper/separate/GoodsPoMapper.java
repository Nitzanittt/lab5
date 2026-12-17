package cn.edu.xmu.javaee.productdemojpa.mapper.separate;

import cn.edu.xmu.javaee.productdemojpa.mapper.separate.po.GoodsPo;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface GoodsPoMapper extends JpaRepository<GoodsPo, Long> {
    List<GoodsPo> findByProductIdOrderByIdAsc(Long productId);
}
