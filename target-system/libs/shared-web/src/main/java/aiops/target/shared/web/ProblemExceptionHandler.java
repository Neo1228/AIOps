package aiops.target.shared.web;

import aiops.target.shared.telemetry.CurrentTrace;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.ErrorResponse;
import org.springframework.web.bind.annotation.ExceptionHandler;

/**
 * 공통 오류 응답 매핑 기반 (design-conventions §5.4). 멱등성 예외와 {@link ProblemDetail} 본문 조립을 담는다.
 *
 * <p>각 서비스 {@code web} 패키지의 {@code @RestControllerAdvice}가 이 클래스를 상속하여 도메인 예외 매핑을 추가한다.
 * 처리되지 않은 예외는 {@link #unexpected}가 맡는다 (계약 불일치 요청은 400, 그 밖은 500).
 */
public abstract class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(ProblemDetail.CONTENT_TYPE);

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    protected ResponseEntity<ProblemDetail> idempotencyKeyReused(
            IdempotencyKeyReusedException e, HttpServletRequest request) {
        return problem(
                HttpStatus.UNPROCESSABLE_CONTENT,
                ErrorCodes.IDEMPOTENCY_KEY_REUSED,
                "idempotency key already used with a different request",
                request);
    }

    @ExceptionHandler(IdempotencyRequestInProgressException.class)
    protected ResponseEntity<ProblemDetail> idempotencyRequestInProgress(
            IdempotencyRequestInProgressException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                ErrorCodes.IDEMPOTENCY_REQUEST_IN_PROGRESS,
                "request with the same idempotency key is in progress",
                request);
    }

    /** 그 밖의 예외. Spring MVC 오류(라우트 부재, 메서드·미디어 타입 불일치)는 상태 코드 유지. */
    @ExceptionHandler(Exception.class)
    protected ResponseEntity<ProblemDetail> unexpected(Exception e, HttpServletRequest request) {
        if (e instanceof ErrorResponse errorResponse
                && errorResponse.getStatusCode().is4xxClientError()) {
            return problem(
                    errorResponse.getStatusCode(),
                    ErrorCodes.INVALID_REQUEST,
                    "request does not match the API contract",
                    request);
        }
        log.error("request failed", e);
        return problem(HttpStatus.INTERNAL_SERVER_ERROR, ErrorCodes.INTERNAL_ERROR, "internal error", request);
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
                CurrentTrace.traceIdOrNull());
        return ResponseEntity.status(status).contentType(PROBLEM_JSON).body(body);
    }
}
