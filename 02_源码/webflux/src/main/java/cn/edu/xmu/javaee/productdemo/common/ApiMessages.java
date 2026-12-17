package cn.edu.xmu.javaee.productdemo.common;

import org.springframework.context.MessageSource;
import org.springframework.context.i18n.LocaleContextHolder;
import org.springframework.stereotype.Component;

import java.util.Locale;

@Component
public class ApiMessages {

    private final MessageSource messageSource;

    public ApiMessages(MessageSource messageSource) {
        this.messageSource = messageSource;
    }

    /**
     * 使用请求头解析出的 Locale 获取消息。
     */
    public String get(ReturnNo code, Locale locale, Object... args) {
        return messageSource.getMessage(code.name(), args, code.name(), locale);
    }

    /**
     * 兼容非请求场景，例如测试或后台任务。
     */
    public String get(ReturnNo code, Object... args) {
        return get(code, LocaleContextHolder.getLocale(), args);
    }
}