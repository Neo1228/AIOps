package aiops.llmgateway.support;

import aiops.llmgateway.invocation.application.IdempotencyKeyReusedException;
import aiops.llmgateway.invocation.application.IdempotencyRequestInProgressException;
import aiops.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.servicekit.ErrorCategory;
import aiops.servicekit.MediaTypes;
import aiops.servicekit.Problem;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.ErrorResponse;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

/**
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/common.yaml {@code ErrorCode}).
 *
 * <p>{@code detail}은 증상만 기재, 원인 추측 금지. 제공자 장애: timeout {@code 504 UPSTREAM_TIMEOUT}, 연결 실패·503 응답
 * {@code 503 UPSTREAM_UNAVAILABLE}, 그 밖의 오류 응답 {@code 502 UPSTREAM_UNAVAILABLE}. 하위 서비스 식별은 응답 대신 로그
 * {@code server.service.name}.
 */
@RestControllerAdvice
public class ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);
    private static final MediaType PROBLEM_JSON = MediaType.parseMediaType(MediaTypes.PROBLEM_JSON);
    private static final String LLM_PROVIDER = "llm-provider";

    @ExceptionHandler(ModelNotFoundException.class)
    ResponseEntity<Problem> modelNotFound(ModelNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.MODEL_NOT_FOUND, "model not found", request);
    }

    @ExceptionHandler(ModelProviderFailedException.class)
    ResponseEntity<Problem> providerFailed(ModelProviderFailedException e, HttpServletRequest request) {
        HttpStatus status = switch (e.failure()) {
            case TIMED_OUT -> HttpStatus.GATEWAY_TIMEOUT;
            case UNAVAILABLE -> HttpStatus.SERVICE_UNAVAILABLE;
            case ERROR_RESPONSE -> HttpStatus.BAD_GATEWAY;
        };
        ErrorCode code =
                status == HttpStatus.GATEWAY_TIMEOUT ? ErrorCode.UPSTREAM_TIMEOUT : ErrorCode.UPSTREAM_UNAVAILABLE;
        log.atWarn()
                .setMessage("downstream call failed: {} {}")
                .addArgument(code)
                .addArgument(e.getMessage())
                .addKeyValue("event", "downstream_call_failed")
                .addKeyValue("error_code", code)
                .addKeyValue("server.service.name", LLM_PROVIDER)
                .addKeyValue("detail", e.getMessage())
                .log();
        return problem(status, code, e.getMessage(), request);
    }

    @ExceptionHandler(IdempotencyKeyReusedException.class)
    ResponseEntity<Problem> idempotencyKeyReused(IdempotencyKeyReusedException e, HttpServletRequest request) {
        return problem(
                HttpStatus.UNPROCESSABLE_CONTENT,
                ErrorCode.IDEMPOTENCY_KEY_REUSED,
                "idempotency key already used with a different request",
                request);
    }

    @ExceptionHandler(IdempotencyRequestInProgressException.class)
    ResponseEntity<Problem> idempotencyRequestInProgress(
            IdempotencyRequestInProgressException e, HttpServletRequest request) {
        return problem(
                HttpStatus.CONFLICT,
                ErrorCode.IDEMPOTENCY_REQUEST_IN_PROGRESS,
                "request with the same idempotency key is in progress",
                request);
    }

    @ExceptionHandler({
        MethodArgumentNotValidException.class,
        HandlerMethodValidationException.class,
        HttpMessageNotReadableException.class,
        MissingRequestHeaderException.class,
        MethodArgumentTypeMismatchException.class
    })
    ResponseEntity<Problem> invalidRequest(Exception e, HttpServletRequest request) {
        return problem(
                HttpStatus.BAD_REQUEST, ErrorCode.INVALID_REQUEST, "request does not match the API contract", request);
    }

    /** 그 밖의 예외. Spring MVC 오류(라우트 부재, 메서드·미디어 타입 불일치)는 상태 코드 유지. */
    @ExceptionHandler(Exception.class)
    ResponseEntity<Problem> unexpected(Exception e, HttpServletRequest request) {
        if (e instanceof ErrorResponse errorResponse
                && errorResponse.getStatusCode().is4xxClientError()) {
            return problem(
                    errorResponse.getStatusCode(),
                    ErrorCode.INVALID_REQUEST,
                    "request does not match the API contract",
                    request);
        }
        log.error("request failed", e);
        return problem(HttpStatus.INTERNAL_SERVER_ERROR, ErrorCode.INTERNAL_ERROR, "internal error", request);
    }

    private static ResponseEntity<Problem> problem(
            HttpStatusCode status, ErrorCode code, String detail, HttpServletRequest request) {
        ErrorCategory category =
                status.is4xxClientError() ? ErrorCategory.POLICY_REJECTION : ErrorCategory.SYSTEM_FAILURE;
        HttpStatus resolved = HttpStatus.resolve(status.value());
        String title = resolved == null ? "HTTP " + status.value() : resolved.getReasonPhrase();
        Object requestId = request.getAttribute(RequestIdFilter.ATTRIBUTE);
        Problem body = new Problem(
                Problem.ABOUT_BLANK,
                title,
                status.value(),
                detail,
                request.getRequestURI(),
                code.name(),
                category,
                requestId == null ? null : requestId.toString(),
                null);
        return ResponseEntity.status(status).contentType(PROBLEM_JSON).body(body);
    }
}
