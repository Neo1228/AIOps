package aiops.target.shared.web;

/** 서비스 간 HTTP 응답의 미디어 타입 이름. */
public final class MediaTypes {

    /** RFC 9457 Problem Details 오류 응답. */
    public static final String PROBLEM_JSON = "application/problem+json";

    private MediaTypes() {}
}
