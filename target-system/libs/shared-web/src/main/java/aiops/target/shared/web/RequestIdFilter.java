package aiops.target.shared.web;

import aiops.target.shared.web.StandardHeaders;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.UUID;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 요청 식별자({@code X-Request-Id}) 확정: 요청 헤더 값(128자 이하) 사용, 누락·초과 시 서버 생성. 응답 헤더와 오류 본문
 * {@code request_id}로 반환.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestIdFilter extends OncePerRequestFilter {

    /** 확정된 요청 식별자의 요청 속성 이름. */
    public static final String ATTRIBUTE = RequestIdFilter.class.getName() + ".requestId";

    private static final int MAX_LENGTH = 128;

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String requestId = request.getHeader(StandardHeaders.REQUEST_ID);
        if (requestId == null || requestId.isBlank() || requestId.length() > MAX_LENGTH) {
            requestId = UUID.randomUUID().toString();
        }
        request.setAttribute(ATTRIBUTE, requestId);
        response.setHeader(StandardHeaders.REQUEST_ID, requestId);
        chain.doFilter(request, response);
    }
}
