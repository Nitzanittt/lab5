package cn.edu.xmu.javaee.productdemojpa;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.data.jpa.repository.config.EnableJpaAuditing;

@SpringBootApplication(scanBasePackages = {"cn.edu.xmu.javaee.core", "cn.edu.xmu.javaee.productdemojpa"})
@EnableJpaAuditing
public class ProductDemoJpaApplication {

    public static void main(String[] args) {
        SpringApplication.run(ProductDemoJpaApplication.class, args);
    }

}
