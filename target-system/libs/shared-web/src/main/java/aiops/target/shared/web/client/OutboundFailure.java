package aiops.target.shared.web.client;

/** 하위 서비스 HTTP 호출 실패. 원인 분류만 담고, 서비스가 자기 실패 열거형으로 매핑한다. */
public final class OutboundFailure extends RuntimeException {

    private static final long serialVersionUID = 1L;

    /** 실패 원인 분류. */
    public enum Kind {
        /** 요청 전체 상한 또는 응답 대기 시간 초과. */
        TIMED_OUT,
        /** 연결 수립 시간 초과. */
        CONNECT_TIMED_OUT,
        /** 연결 거부 등 연결 수립 실패. */
        CONNECTION_FAILED,
        /** 응답 없이 연결이 끊김. */
        NO_RESPONSE,
        /** 호출 스레드 인터럽트. */
        INTERRUPTED,
        /** 그 밖의 실패. */
        OTHER
    }

    private final Kind kind;

    OutboundFailure(Kind kind, String symptom, Throwable cause) {
        super(symptom, cause);
        this.kind = kind;
    }

    public Kind kind() {
        return kind;
    }
}
