package aiops.target.chat.web;

import aiops.target.chat.conversation.application.MessageExchangeFailedException;
import aiops.target.chat.conversation.domain.AgentOrchestratorFailedException;
import aiops.target.chat.conversation.domain.AgentRunRejectedException;
import aiops.target.chat.conversation.domain.AttachmentLimitExceededException;
import aiops.target.chat.conversation.domain.AttachmentNotFoundException;
import aiops.target.chat.conversation.domain.ConversationNotFoundException;
import aiops.target.chat.conversation.domain.InvalidAttachmentException;
import aiops.target.chat.conversation.domain.InvalidMessageException;
import aiops.target.chat.conversation.domain.InvalidPageTokenException;
import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.shared.web.ProblemDetail;
import aiops.target.shared.web.ProblemExceptionHandler;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.HandlerMethodValidationException;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

/**
 * 예외 → RFC 9457 Problem 응답 매핑 (design-conventions §5.4, contracts/http/common.yaml {@code ErrorCode}).
 *
 * <p>{@code detail}은 증상만 기재, 원인 추측·하위 서비스 이름 금지. 하위 정책 거절(AGENT_NOT_FOUND, WORKSPACE_NOT_FOUND,
 * QUOTA_EXCEEDED)은 같은 코드·상태 전달. 하위 시스템 장애: timeout {@code 504 UPSTREAM_TIMEOUT}, 연결 실패·503 응답
 * {@code 503 UPSTREAM_UNAVAILABLE}, 그 밖의 오류 응답 {@code 502 UPSTREAM_UNAVAILABLE}. 하위 서비스 식별은 로그
 * {@code server.service.name} 한정 (ConversationService 사건 로그).
 */
@RestControllerAdvice
public class ChatApiProblemExceptionHandler extends ProblemExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ProblemExceptionHandler.class);

    @ExceptionHandler(InvalidMessageException.class)
    ResponseEntity<ProblemDetail> invalidMessage(InvalidMessageException e, HttpServletRequest request) {
        return problem(HttpStatus.BAD_REQUEST, ErrorCode.INVALID_MESSAGE, e.getMessage(), request);
    }

    @ExceptionHandler(ConversationNotFoundException.class)
    ResponseEntity<ProblemDetail> conversationNotFound(ConversationNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.CONVERSATION_NOT_FOUND, "conversation not found", request);
    }

    @ExceptionHandler(AttachmentNotFoundException.class)
    ResponseEntity<ProblemDetail> attachmentNotFound(AttachmentNotFoundException e, HttpServletRequest request) {
        return problem(HttpStatus.NOT_FOUND, ErrorCode.ATTACHMENT_NOT_FOUND, "attachment not found", request);
    }

    @ExceptionHandler(AttachmentLimitExceededException.class)
    ResponseEntity<ProblemDetail> attachmentLimitExceeded(
            AttachmentLimitExceededException e, HttpServletRequest request) {
        return problem(HttpStatus.CONFLICT, ErrorCode.ATTACHMENT_LIMIT_EXCEEDED, e.getMessage(), request);
    }

    @ExceptionHandler(InvalidAttachmentException.class)
    ResponseEntity<ProblemDetail> invalidAttachment(InvalidAttachmentException e, HttpServletRequest request) {
        return problem(HttpStatus.UNPROCESSABLE_CONTENT, ErrorCode.INVALID_ATTACHMENT, e.getMessage(), request);
    }

    @ExceptionHandler(AgentRunRejectedException.class)
    ResponseEntity<ProblemDetail> agentRunRejected(AgentRunRejectedException e, HttpServletRequest request) {
        MessageErrorCode code = e.rejection().errorCode();
        return messageFailed(code, code.representativeHttpStatus(), e.getMessage(), request);
    }

    @ExceptionHandler(AgentOrchestratorFailedException.class)
    ResponseEntity<ProblemDetail> agentOrchestratorFailed(
            AgentOrchestratorFailedException e, HttpServletRequest request) {
        return messageFailed(e.failure().errorCode(), e.failure().httpStatus(), e.getMessage(), request);
    }

    /** 멱등 재요청: 최초 응답의 상태 그대로 응답 (상태 미기록 이전 행은 오류 코드의 대표 상태, ADR-0009). */
    @ExceptionHandler(MessageExchangeFailedException.class)
    ResponseEntity<ProblemDetail> messageExchangeFailed(MessageExchangeFailedException e, HttpServletRequest request) {
        return messageFailed(e.error().code(), e.error().httpStatus(), e.error().message(), request);
    }

    @ExceptionHandler({
        MethodArgumentNotValidException.class,
        HandlerMethodValidationException.class,
        HttpMessageNotReadableException.class,
        MissingRequestHeaderException.class,
        MethodArgumentTypeMismatchException.class,
        InvalidPageTokenException.class
    })
    ResponseEntity<ProblemDetail> invalidRequest(Exception e, HttpServletRequest request) {
        return problem(
                HttpStatus.BAD_REQUEST, ErrorCode.INVALID_REQUEST, "request does not match the API contract", request);
    }

    /** DB 연결 획득 실패(트랜잭션 시작 포함)·일시 오류. */
    @ExceptionHandler({
        DataAccessResourceFailureException.class,
        TransientDataAccessException.class,
        CannotCreateTransactionException.class
    })
    ResponseEntity<ProblemDetail> databaseUnavailable(RuntimeException e, HttpServletRequest request) {
        log.warn("request failed on database access: {}", e.toString());
        return problem(
                HttpStatus.SERVICE_UNAVAILABLE,
                ErrorCode.UPSTREAM_UNAVAILABLE,
                "service temporarily unavailable",
                request);
    }

    private static ResponseEntity<ProblemDetail> messageFailed(
            MessageErrorCode code, int httpStatus, String detail, HttpServletRequest request) {
        return problem(HttpStatus.valueOf(httpStatus), ErrorCode.valueOf(code.name()), detail, request);
    }
}
