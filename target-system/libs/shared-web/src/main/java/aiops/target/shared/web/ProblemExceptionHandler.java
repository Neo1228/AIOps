package aiops.target.shared.web;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;

/**
 * 공통 오류 응답 매핑 기반 (design-conventions §5.4). 멱등성 예외와 {@link ProblemDetail} 본문 조립을 담는다.
 *
 * <p>각 서비스 {@code web} 패키지의 {@code @RestControllerAdvice}가 이 클래스를 상속하여 도메인 예외 매핑을 추가한다.
 */
public abstract class ProblemExceptionHandler {

    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(ProblemDetail.CONTENT_TYPE);

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    protected ResponseEntity<ProblemDetail> idempotencyKeyReused(
            IdempotencyKeyReusedException e, HttpServletRequest request) {
        return problem(
                HttpStatus.UNPROCESSABLE_CONTENT,
                "IDEMPOTENCY_KEY_REUSED",
                "idempotency key already used with a different request",
                request);
    }

    @ExceptionHandler(IdempotencyRequestInProgressException.class)
    protected ResponseEntity<ProblemDetail> idempotencyRequestInProgress(
            IdempotencyRequestInProgressException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                "IDEMPOTENCY_REQUEST_IN_PROGRESS",
                "request with the same idempotency key is in progress",
                request);
    }

    protected static ResponseEntity<ProblemDetail> problem(
            HttpStatusCode status, Enum<?> code, String detail, HttpServletRequest request) {
        return problem(status, code.name(), detail, request.getRequestURI(), request);
    }

    protected static ResponseEntity<ProblemDetail> problem(
            HttpStatusCode status, String code, String detail, HttpServletRequest request) {
        return problem(status, code, detail, request.getRequestURI(), request);
    }

    protected static ResponseEntity<ProblemDetail> problem(
            HttpStatusCode status, Enum<?> code, String detail, String instance, HttpServletRequest request) {
        return problem(status, code.name(), detail, instance, request);
    }

    protected static ResponseEntity<ProblemDetail> problem(
            HttpStatusCode status, String code, String detail, String instance, HttpServletRequest request) {
        ErrorCategory category =
                status.is4xxClientError() ? ErrorCategory.POLICY_REJECTION : ErrorCategory.SYSTEM_FAILURE;
        HttpStatus resolved = HttpStatus.resolve(status.value());
        String title = resolved == null ? "HTTP " + status.value() : resolved.getReasonPhrase();
        Object requestId = request.getAttribute(RequestIdFilter.ATTRIBUTE);
        ProblemDetail body = new ProblemDetail(
                ProblemDetail.ABOUT_BLANK,
                title,
                status.value(),
                detail,
                instance,
                code,
                category,
                requestId == null ? null : requestId.toString(),
                null);
        return ResponseEntity.status(status).contentType(PROBLEM_JSON).body(body);
    }
}
