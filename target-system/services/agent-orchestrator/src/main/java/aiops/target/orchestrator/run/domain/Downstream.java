package aiops.target.orchestrator.run.domain;

/** 하위 서비스. 이름은 로그·span의 {@code server.service.name} 전용, 응답 본문 노출 금지 (design-conventions §5.4). */
public enum Downstream {
    USAGE_SERVICE("usage-service"),
    LLM_GATEWAY("llm-gateway"),
    TOOL_RUNTIME("tool-runtime");

    private final String serviceName;

    Downstream(String serviceName) {
        this.serviceName = serviceName;
    }

    public String serviceName() {
        return serviceName;
    }
}
