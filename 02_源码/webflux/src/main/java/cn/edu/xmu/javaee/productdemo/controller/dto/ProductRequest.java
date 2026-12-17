package cn.edu.xmu.javaee.productdemo.controller.dto;

import cn.edu.xmu.clonefactory.CopyTo;
import cn.edu.xmu.javaee.productdemo.config.CreateGroup;
import cn.edu.xmu.javaee.productdemo.config.UpdateGroup;
import cn.edu.xmu.javaee.productdemo.service.domain.ProductCommand;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;

@CopyTo(ProductCommand.class)
public record ProductRequest(
        @NotBlank(groups = CreateGroup.class, message = "Product's name can not be null")
        @Size(max = 128, groups = {CreateGroup.class, UpdateGroup.class}, message = "Product name is too long")
        String name,

        @PositiveOrZero(groups = {CreateGroup.class, UpdateGroup.class}, message = "Original price can not be negative")
        Long originalPrice,

        @PositiveOrZero(groups = {CreateGroup.class, UpdateGroup.class}, message = "Weight can not be negative")
        Long weight,

        @Size(max = 128, groups = {CreateGroup.class, UpdateGroup.class}, message = "Barcode is too long")
        String barcode,

        @Size(max = 64, groups = {CreateGroup.class, UpdateGroup.class}, message = "Unit is too long")
        String unit,

        @Size(max = 128, groups = {CreateGroup.class, UpdateGroup.class}, message = "Origin place is too long")
        String originPlace
) {
}