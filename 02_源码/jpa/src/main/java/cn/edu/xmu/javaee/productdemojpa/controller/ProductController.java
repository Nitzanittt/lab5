package cn.edu.xmu.javaee.productdemojpa.controller;

import cn.edu.xmu.javaee.core.bean.RequestVariables;
import cn.edu.xmu.javaee.core.exception.BusinessException;
import cn.edu.xmu.javaee.core.model.ReturnNo;
import cn.edu.xmu.javaee.core.model.ReturnObject;
import cn.edu.xmu.javaee.core.model.UserToken;
import cn.edu.xmu.javaee.core.util.JacksonUtil;
import jakarta.servlet.http.HttpServletRequest;
import cn.edu.xmu.javaee.productdemojpa.service.ProductService;
import cn.edu.xmu.javaee.productdemojpa.service.vo.CustomerProductVo;
import cn.edu.xmu.javaee.productdemojpa.util.AdminIdentity;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.context.MessageSource;
import org.springframework.context.i18n.LocaleContextHolder;
import org.springframework.context.support.MessageSourceAccessor;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Objects;

import static cn.edu.xmu.javaee.core.model.Constants.PLATFORM;
import static cn.edu.xmu.javaee.productdemojpa.util.Common.changeHttpStatus;
import static cn.edu.xmu.javaee.productdemojpa.util.Common.getI18nMessage;

/**
 * 商品控制器
 * @author Ming Qiu
 */
@RestController /*Restful的Controller对象*/
@RequestMapping(value = "/products", produces = "application/json;charset=UTF-8")
@Slf4j
@RequiredArgsConstructor
public class ProductController {

    private final  ProductService productService;
    private final MessageSource messageSource;
    private final RequestVariables requestVariables;

    /**
     * 管理员查询商品信息（实验五正式被测接口）。
     * 管理员所属店铺取自 Authorization 中的 UserToken.departId，与实验三的管理员身份机制一致；
     * departId 为 0 表示平台管理员，可查看全部店铺的商品。查询仍走实验三原有的商品归属校验，
     * 并保留在售记录与关联商品的查询。
     */
    @GetMapping("{id}")
    public ReturnObject getProductById(@PathVariable("id") Long id, HttpServletRequest request, HttpServletResponse response) {
        log.debug("getProductById: id = {} " ,id);
        MessageSourceAccessor messageSourceAccessor = new MessageSourceAccessor(this.messageSource, LocaleContextHolder.getLocale());
        ReturnObject retObj = null;
        try {
            AdminIdentity.Token token = this.resolveAdmin(request);
            UserToken user = new UserToken(token.userId(), "admin" + token.userId(), token.departId(), null);
            this.requestVariables.setUser(user);
            // departId 已由 AdminIdentity 严格校验，0 表示平台，其余即店铺范围；
            // 不再对缺失 departId 的请求回退成平台身份。
            CustomerProductVo product = this.productService.retrieveProductByID(token.departId(), id);
            retObj = new ReturnObject(ReturnNo.OK, messageSourceAccessor.getMessage(ReturnNo.OK.getMessage()), product);
        }
        catch (BusinessException e){
            retObj = new ReturnObject(e.getErrno(), canonicalMessage(e.getErrno(), messageSourceAccessor));
        }
        changeHttpStatus(retObj.getCode(), response);
        return  retObj;
    }

    /**
     * 从 Authorization 请求头解析管理员身份，缺失或非法时返回 401。
     * 解析规则集中在 {@link AdminIdentity}，与 WebFlux 版本逐条一致。
     */
    private AdminIdentity.Token resolveAdmin(HttpServletRequest request) throws BusinessException {
        return AdminIdentity.parse(request.getHeader("Authorization"));
    }

    /**
     * 两个版本对同一异常输出同一条消息，避免 i18n 模板差异造成响应体不一致。
     */
    private String canonicalMessage(ReturnNo code, MessageSourceAccessor messageSourceAccessor) {
        switch (code) {
            case AUTH_NEED_LOGIN:
                return "Need login";
            case RESOURCE_ID_NOTEXIST:
                return "Resource does not exist";
            case RESOURCE_ID_OUTSCOPE:
                return "Resource exceeds the permitted shop scope";
            default:
                return messageSourceAccessor.getMessage(code.getMessage());
        }
    }

    @GetMapping("")
    public ReturnObject searchProductByName(@RequestParam String name, HttpServletResponse response) {
        MessageSourceAccessor messageSourceAccessor = new MessageSourceAccessor(this.messageSource, LocaleContextHolder.getLocale());
        ReturnObject retObj = null;
        try{
            List<CustomerProductVo> data = this.productService.retrieveCustomerProductByName(PLATFORM, name);
            retObj = new ReturnObject(ReturnNo.OK, messageSourceAccessor.getMessage(ReturnNo.OK.getMessage()), data);
        }
        catch (BusinessException e){
            retObj = new ReturnObject(e.getErrno(), getI18nMessage(e,messageSourceAccessor));
        }
        changeHttpStatus(retObj.getCode(), response);
        return  retObj;
    }


}
