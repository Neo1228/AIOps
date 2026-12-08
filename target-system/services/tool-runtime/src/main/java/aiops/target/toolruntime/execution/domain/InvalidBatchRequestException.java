package aiops.target.toolruntime.execution.domain;

/** 일괄 실행 요청 자체의 오류(중복 tool_call_id 등). HTTP {@code 400 INVALID_REQUEST}. */
public class InvalidBatchRequestException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public InvalidBatchRequestException(String message) {
        super(message);
    }
}
